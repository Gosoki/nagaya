from __future__ import annotations

import hashlib
import ipaddress
import logging
import threading
import time

import anyio
from anyio.lowlevel import RunVar
from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlmodel import Session

from app.auth import authenticate, current_member, make_token
from app.db import get_session
from app.errors import AppError
from app.models import Member
from app.schemas import LoginIn, LoginOut, MemberOut

router = APIRouter(prefix="/api/auth", tags=["auth"])

log = logging.getLogger("nagaya")

# ---------------------------------------------------------------- 登录节流
#
# 原来登录不限次数：局域网里谁都能对着 /api/auth/login 一秒试几十个密码。
# **按「这台机器 + 这个登录名」记**，不只按登录名：只按登录名的话，
# 任何人故意输错五次就能把室友锁在门外。
# 前 FREE_TRIES 次随便错；之后每错一次要等的时间翻倍，封顶 MAX_WAIT 秒。
# 放在进程内存里：重启就清零 —— 三个人的规模，不值得为它建表。

FREE_TRIES = 5
BASE_WAIT = 30
MAX_WAIT = 15 * 60
_fails: dict[tuple[str, str], tuple[int, float]] = {}
#: 「查还能不能试 → 记一次失败」必须是一步：并发发 30 个错密码的话，
#: 先查后记的写法 30 个都查到「还没到 5 次」，全部真的验了密码
_lock = threading.Lock()


def _wait_left(key: tuple[str, str], now: float) -> int:
    n, last = _fails.get(key, (0, 0.0))
    if n < FREE_TRIES:
        return 0
    wait = min(BASE_WAIT * 2 ** (n - FREE_TRIES), MAX_WAIT)
    return max(0, int(last + wait - now + 0.999))


#: 节流表最多记这么多条。先清过期的；还超就从最久没动静的清起 ——
#: 原来只清「过期的」，一直换着名字刷的话一条都清不掉
MAX_TRACKED = 1000


def _note_fail(key: tuple[str, str], now: float) -> None:
    n, _ = _fails.get(key, (0, 0.0))
    _fails[key] = (n + 1, now)
    if len(_fails) > MAX_TRACKED:                # 防有人换着名字刷，把内存撑大
        for k, (_, t) in list(_fails.items()):
            if now - t > MAX_WAIT:
                del _fails[k]
        if len(_fails) > MAX_TRACKED:
            # **还锁着的不清。** 被锁住的那条刷新不了时间戳，按「最久没动静」它永远排第一 ——
            # 原来换 1001 个名字各错一次就能把它挤掉，白拿 5 次机会，等于节流形同虚设。
            # 锁最长 MAX_WAIT，到点自然能清；表因此能多长，受攻击者自己验密码的速度限着
            idle = [kv for kv in _fails.items() if _wait_left(kv[0], now) == 0]
            for k, _ in sorted(idle, key=lambda kv: kv[1][1])[: len(_fails) - MAX_TRACKED]:
                del _fails[k]


def claim_try(key: tuple[str, str]) -> None:
    """要验一次密码之前调：还在等就 429；不在等就**先记成一次失败**（验对了再 forget）。

    「查还能不能试 → 记一次失败」在一把锁里一步做完：同一时刻最多放 FREE_TRIES 个进去。
    在验密码**之前**就挡：挡在之后的话，攻击者照样拿到了「这次对不对」
    """
    now = time.monotonic()
    with _lock:
        wait = _wait_left(key, now)
        if wait:
            raise AppError("too_many_logins", f"retry in {wait}s", status=429, seconds=wait)
        _note_fail(key, now)


def forget(key: tuple[str, str]) -> None:
    """验对了：这一路的失败记录清掉"""
    with _lock:
        _fails.pop(key, None)


def to_member_out(m: Member, viewer: int | None = None) -> MemberOut:
    """`viewer` 给了、又不是本人：登录名留空。

    个人设置里写着「登录名只有自己看得到」—— 原来接口却把每个人的登录名发给所有人，
    那是一对凭据的一半。建人的那一次不给 viewer：新室友的登录名是加人的那位亲手敲的，
    还得由他转告
    """
    data = m.model_dump()
    blob = data.pop("avatar", None)
    if viewer is not None and viewer != m.id:
        data["name"] = ""
    return MemberOut(
        **data,
        is_active=m.is_active(),
        # 地址里带版本号和内容指纹：换一次头像地址就变，旧的那张可以放心长缓存。
        # 光靠版本号不够 —— 恢复一份旧备份会把号码退回去，之后再换的头像会撞上
        # 别的手机早就缓存过的那个地址，一直显示恢复之前的照片
        avatar=f"/api/members/{m.id}/avatar?v={m.avatar_version}-{hashlib.sha1(blob).hexdigest()[:8]}"
        if blob else None,
    )


#: 同时最多几个登录在跑 bcrypt。换着名字刷登录时每次都要真跑一遍（查无此人也跑 dummy hash 防枚举），
#: 节流按「机器+名字」记、换名字就是新的一路，挡不住；不限的话会把 anyio 默认的 40 个线程全占住，
#: 已登录的人看账单也得排队。限住之后被刷时只有登录本身变慢。
#: 是资源上限不是判定规则，不进 settings_spec
LOGIN_CONCURRENCY = 2
#: **每个事件循环各一个**（anyio 自己的默认线程池限额也是这么放的）。线上只有一个循环；
#: 测试的 TestClient 每个请求开一个新循环，跨循环共用一个 limiter 时，在别的循环里排队的那个
#: 永远等不到唤醒 —— 实测并发登录用例直接挂死
_login_limiter: RunVar[anyio.CapacityLimiter] = RunVar("login_limiter")


def _limiter() -> anyio.CapacityLimiter:
    try:
        return _login_limiter.get()
    except LookupError:
        limiter = anyio.CapacityLimiter(LOGIN_CONCURRENCY)
        _login_limiter.set(limiter)
        return limiter


_proxy_warned = False


def _warn_untrusted_proxy(request: Request) -> None:
    """前面有反代、却没告诉后端它的地址：看到的「来源」全是反代，登录节流就从「按机器」
    退化成「按名字」，外面的人连错几次，本人在新手机上也会被挡。每个进程说一次。

    认了反代的话 uvicorn 会把来源换成 X-Forwarded-For 里的那一个，所以「来源不在头里」
    就是没认。只提示不自动信任：这个头谁都能写"""
    global _proxy_warned
    forwarded = ",".join(request.headers.getlist("x-forwarded-for"))
    if _proxy_warned or not forwarded or request.client is None:
        return
    host = request.client.host
    try:
        near = ipaddress.ip_address(host).is_private        # 回环也算在里面
    except ValueError:
        return
    if near and host not in [x.strip() for x in forwarded.split(",")]:
        _proxy_warned = True
        log.warning(
            "请求是经反代 %s 转来的，但后端没认它：登录来源全被看成这一个地址，防猜密码的限次会连累本人。"
            "把它加进 FORWARDED_ALLOW_IPS（见 README「HTTPS」）", host,
        )


@router.post("/login", response_model=LoginOut)
async def login(body: LoginIn, request: Request, session: Session = Depends(get_session)) -> LoginOut:
    _warn_untrusted_proxy(request)
    key = (request.client.host if request.client else "?", body.name.strip().lower())
    claim_try(key)   # 只拿一下 threading.Lock，不阻塞事件循环
    # 查库和 bcrypt 都在线程里跑（engine 是 check_same_thread=False；session 在几个线程间先后用，从不并发）。
    # **不能**改成同步 def 再拿信号量包 bcrypt：排队的请求照样各占着线程池的一个线程，等于没修
    member = await anyio.to_thread.run_sync(
        authenticate, session, body.name, body.password, limiter=_limiter()
    )
    if member is None:
        # 同样不配码：登录页是按 e.status === 401 显示「用户名或密码不对」的
        # （别的状态码要原样说出来 —— 断网时说成密码错会让人一遍遍改密码）
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "用户名或密码不对")
    forget(key)
    return LoginOut(token=make_token(member), member=to_member_out(member))


@router.get("/me", response_model=MemberOut)
def me(member: Member = Depends(current_member)) -> MemberOut:
    return to_member_out(member)


@router.post("/renew", response_model=dict[str, str])
def renew(member: Member = Depends(current_member)) -> dict[str, str]:
    """拿还没过期的 token 换一张新的。90 天是给「不用了的设备」设的期限，
    天天在用的人不该到点被踢；改过密码的旧 token 在 current_member 那儿就进不来。
    旧的那张不作废，照样到它自己的期限"""
    return {"token": make_token(member)}
