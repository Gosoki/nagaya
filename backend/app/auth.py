"""登录 —— 每人一个账号，token 90 天，一直在用的会自己续（routers/auth.renew）。

密钥优先读环境变量；没有就在 data/ 下生成一份并持久化 —— 否则每次重启
所有人都被踢下线，手机上尤其烦人。
"""

from __future__ import annotations

import datetime as dt
import hmac
import logging
import os
import secrets
from pathlib import Path

import bcrypt
import jwt
from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlmodel import Session, select

from app.db import DB_PATH, get_session
from app.errors import AppError
from app.models import Member

ALGORITHM = "HS256"
TOKEN_DAYS = 90
#: bcrypt 只认前 72 字节，超长密码会被悄悄截断，不如直接拒绝
MAX_PASSWORD_BYTES = 72
#: 自己在环境变量里给的签名密钥至少这么长（HS256 推荐的下限）。自动生成的 .secret 是 64 个字符
MIN_SECRET_BYTES = 32

log = logging.getLogger("nagaya")

_bearer = HTTPBearer(auto_error=False)


def _load_secret() -> str:
    env = os.getenv("NAGAYA_SECRET")
    if env:
        if len(env.encode()) < MIN_SECRET_BYTES:
            # 只警告不拒绝启动：拒绝的话，已经这么配着的那台一升级就起不来。
            # 短密钥的后果是拿到一张 token 就能离线把密钥试出来，再给 token 的主人
            # 重签一张永不过期的（别人的伪造不了：token 里还有一道按各人密码哈希算的指纹）
            log.warning(
                "NAGAYA_SECRET 只有 %d 字节，不到 %d —— 建议删掉这个环境变量，用自动生成的 data/.secret",
                len(env.encode()), MIN_SECRET_BYTES,
            )
        return env
    path = Path(DB_PATH).parent / ".secret"
    if path.exists():
        value = path.read_text(encoding="utf-8").strip()
        # 空文件（上次写到一半断了电、盘满）当成没有：拿空串当密钥的话每次登录都是 500。
        # 重新生成不丢任何东西 —— 空密钥从来没签出过 token
        if value:
            return value
    value = secrets.token_urlsafe(48)
    # 先写旁边、收紧权限、再改名：正式名字上永远是完整的一份，也从不带着宽权限出现
    part = path.with_name(".secret.part")
    part.write_text(value, encoding="utf-8")
    part.chmod(0o600)
    os.replace(part, path)
    return value


SECRET = _load_secret()


def hash_password(raw: str) -> str:
    # 抛 AppError 而不是裸 ValueError：裸的那个没人接，一路冒到 FastAPI 顶上变成
    # 500「Internal Server Error」。这是个中日文界面的 App，拿一句中文当密码
    # （25 个汉字就是 75 字节）是最自然的写法，不该以「服务器坏了」收场。
    # 走 {code,message,detail} 这条线，文案才留在前端 —— 后端不返界面文案
    if len(raw.encode()) > MAX_PASSWORD_BYTES:
        raise AppError(
            "password_too_long",
            f"password exceeds {MAX_PASSWORD_BYTES} bytes",
            limit=MAX_PASSWORD_BYTES,
        )
    return bcrypt.hashpw(raw.encode(), bcrypt.gensalt()).decode()


def verify_password(raw: str, hashed: str) -> bool:
    if not hashed or len(raw.encode()) > MAX_PASSWORD_BYTES:
        return False
    try:
        return bcrypt.checkpw(raw.encode(), hashed.encode())
    except ValueError:
        return False


def session_tag(member: Member) -> str:
    """把「这个人现在的密码」压成一个短指纹，写进 token 当版本号。

    改了密码，旧 token 就该当场作废 —— 手机丢了、或者被人瞄到密码时，
    改密码是唯一的自救动作，而它原来不断任何已经发出去的 session
    （token 管 90 天）。

    **不另加一个版本号字段**：密码哈希本来就随密码变，拿它当版本号刚好，
    一个字节的 schema 都不用动。（写这段的时候还没切 Alembic，不能给老表加列；
    现在能加了，但这个做法本身没有要改的理由。）

    过一道 HMAC 而不是直接截哈希：token 的 payload 是 base64，谁拿到 token
    谁就读得到。虽然那个人本来就是他自己，但没必要顺手把密码哈希的指纹也发出去。
    """
    return hmac.new(SECRET.encode(), member.password_hash.encode(), "sha256").hexdigest()[:16]


def make_token(member: Member) -> str:
    now = dt.datetime.now(dt.timezone.utc)
    return jwt.encode(
        {
            "sub": str(member.id),
            "pw": session_tag(member),
            "iat": now,
            "exp": now + dt.timedelta(days=TOKEN_DAYS),
        },
        SECRET,
        algorithm=ALGORITHM,
    )


def current_member(
    creds: HTTPAuthorizationCredentials | None = Depends(_bearer),
    session: Session = Depends(get_session),
) -> Member:
    # 这一屏的 401 **故意不走 code 那条线**：前端在读 body 之前就按状态码短路了
    # （client.ts 看到 401 直接清 token 跳登录页），给它配个码也没人会读到。
    # 其它路由错都已经改成 {code,message,detail} 了，见 app/errors.py
    if creds is None:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "未登录")
    try:
        payload = jwt.decode(creds.credentials, SECRET, algorithms=[ALGORITHM])
    except jwt.ExpiredSignatureError:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "登录已过期，请重新登录") from None
    except jwt.InvalidTokenError:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "登录信息无效") from None

    member = session.get(Member, int(payload["sub"]))
    if member is None:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "账号不存在")
    # 密码换过了 —— 这张 token 是改之前发的。**没有 pw 的老 token 也一并作废**：
    # 宽容一次就等于永远留着那个洞，而代价只是大家重登一次
    if not hmac.compare_digest(payload.get("pw", ""), session_tag(member)):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "密码改过了，请重新登录")
    return member


#: 查无此人时也照样跑一次 bcrypt。不跑的话「用户名不存在」几毫秒就回，
#: 「密码不对」要两三百毫秒 —— 按响应时间就能把三个人的登录名挨个试出来
_DUMMY_HASH = bcrypt.hashpw(b"nagaya-dummy", bcrypt.gensalt()).decode()

#: 密码最短多少位。前端改密码那一格早就要求 6 位，后端得是同一条线，
#: 否则绕过界面直接打接口就能设成一位数
MIN_PASSWORD_LEN = 6


def authenticate(session: Session, name: str, password: str) -> Member | None:
    member = session.exec(select(Member).where(Member.name == name)).first()
    if member is None:
        verify_password(password, _DUMMY_HASH)
        return None
    if not verify_password(password, member.password_hash):
        return None
    return member
