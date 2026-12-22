"""2026-09 审计里安全那一组的回归。每条都对应一次实地复现过的问题。"""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.core.rules import RuleError, expand
from app.models import Member


def test_login_is_throttled_after_repeated_failures(client: TestClient, auth, members) -> None:
    """原来登录不限次数：局域网里一秒能试几十个密码。前 5 次随便错，之后要等。"""
    for _ in range(5):
        r = client.post("/api/auth/login", json={"name": "a", "password": "wrong"})
        assert r.status_code == 401
    r = client.post("/api/auth/login", json={"name": "a", "password": "wrong"})
    assert r.status_code == 429
    assert r.json()["code"] == "too_many_logins"
    assert r.json()["detail"]["seconds"] > 0
    # 等待期间连对的密码也不验 —— 否则攻击者照样拿到了「这次对不对」
    r = client.post("/api/auth/login", json={"name": "a", "password": "pw123456"})
    assert r.status_code == 429


def test_throttle_is_per_name_so_nobody_can_lock_out_a_roommate(client: TestClient, auth) -> None:
    """按「这台机器 + 这个登录名」记：对着 b 乱试，不影响 a 登录。"""
    for _ in range(8):
        client.post("/api/auth/login", json={"name": "b", "password": "wrong"})
    r = client.post("/api/auth/login", json={"name": "a", "password": "pw123456"})
    assert r.status_code == 200


def test_spraying_junk_names_cannot_evict_a_lockout(client: TestClient, auth, monkeypatch) -> None:
    """节流表满了要清的时候，**还锁着的那条不许清**：原来换 1001 个名字各错一次，
    被锁住的 (这台机器, a) 就被当成「最久没动静」的挤掉，又白拿 5 次"""
    from app.routers import auth as auth_router

    monkeypatch.setattr(auth_router, "MAX_TRACKED", 3)
    for _ in range(6):
        r = client.post("/api/auth/login", json={"name": "a", "password": "wrong"})
    assert r.status_code == 429
    for i in range(5):
        client.post("/api/auth/login", json={"name": f"junk{i}", "password": "wrong"})
    assert client.post("/api/auth/login", json={"name": "a", "password": "wrong"}).status_code == 429


def test_old_password_check_is_throttled_too(client: TestClient, auth, members: list[Member]) -> None:
    """改密码要先报旧密码。不节流的话，拿到 token 的人能对着这里无限猜，猜中就把本人锁在门外"""
    url = f"/api/members/{members[0].id}"
    for _ in range(5):
        r = client.patch(url, json={"password": "newpass99", "old_password": "guess"}, headers=auth)
        assert r.status_code == 403
    r = client.patch(url, json={"password": "newpass99", "old_password": "guess"}, headers=auth)
    assert r.status_code == 429 and r.json()["code"] == "too_many_logins"
    # 等待期间连对的旧密码也不验
    r = client.patch(url, json={"password": "newpass99", "old_password": "pw123456"}, headers=auth)
    assert r.status_code == 429


def test_success_resets_the_counter(client: TestClient, auth) -> None:
    for _ in range(4):
        client.post("/api/auth/login", json={"name": "a", "password": "wrong"})
    assert client.post("/api/auth/login", json={"name": "a", "password": "pw123456"}).status_code == 200
    for _ in range(5):
        assert client.post("/api/auth/login", json={"name": "a", "password": "wrong"}).status_code == 401


def test_password_minimum_length(client: TestClient, auth, members: list[Member]) -> None:
    """前端改密码那一格要 6 位，后端原来不管 —— 绕过界面就能设成一位数。"""
    r = client.patch(
        f"/api/members/{members[0].id}", json={"password": "123", "old_password": "pw123456"}, headers=auth
    )
    assert r.status_code == 400
    assert r.json()["code"] == "password_too_short"
    r = client.post("/api/members", json={"name": "d", "password": "12"}, headers=auth)
    assert r.json()["code"] == "password_too_short"


def test_oversized_body_is_rejected_before_auth(client: TestClient) -> None:
    """请求体原来没有上限，未登录就能 POST 几个 G 把进程撑满。"""
    r = client.post(
        "/api/entries", content=b"x" * (1024 * 1024 + 1), headers={"content-type": "application/json"}
    )
    assert r.status_code == 413
    assert r.json()["code"] == "payload_too_large"


def test_backup_path_cannot_point_into_the_web_root(client: TestClient, auth) -> None:
    """备份是整本账的明文（含密码哈希）。指进前端产物目录，未登录就能下载。"""
    web = Path(__file__).resolve().parents[2] / "frontend" / "dist" / "pwa"
    r = client.put("/api/settings/backup_path", json={"value": str(web)}, headers=auth)
    assert r.status_code == 400
    assert r.json()["code"] == "setting_invalid"
    r = client.put("/api/settings/backup_path", json={"value": "a\x00b"}, headers=auth)
    assert r.status_code == 400


def test_database_files_are_never_served_as_static() -> None:
    """就算有 .db 落进了前端目录，也不许从静态回退里发出去。"""
    from app.main import app
    from app.spa import DIST

    if not DIST.is_dir():
        pytest.skip("前端还没打包")
    r = TestClient(app).get("/nagaya-20260101-000000.db")
    assert r.status_code == 404


def test_unknown_remainder_rule_is_rejected_up_front() -> None:
    """原来要等到哪天真有除不尽的 1 円才报错。"""
    with pytest.raises(RuleError):
        expand({"mode": "equal", "remainder_to": "nobody"}, [1, 2, 3])


def test_display_order_is_bounded(client: TestClient, auth) -> None:
    """2^63-1 的排序号会让之后「新建」溢出，翻成一个误导人的 404。"""
    r = client.post("/api/memos", json={"title": "x", "display_order": 2**63 - 1}, headers=auth)
    assert r.status_code == 422


def test_config_changes_are_audited(client: TestClient, auth, members, session) -> None:
    """成员、分类、设置的改动也留痕（审计 integrity-6）；密码哈希和头像不进日志。"""
    from sqlmodel import select

    from app.models import AuditLog

    a = members[0]
    client.patch(f"/api/members/{members[1].id}", json={"display_name": "B2"}, headers=auth)
    r = client.post("/api/categories", json={"name": "网费", "monthly": True}, headers=auth)
    client.patch(f"/api/categories/{r.json()['id']}", json={"same_as_last": True}, headers=auth)
    client.put("/api/settings/remainder_to", json={"value": "order"}, headers=auth)
    # 改密码放最后：一改旧 token 就作废了
    client.patch(f"/api/members/{a.id}", json={"password": "newpass1", "old_password": "pw123456"}, headers=auth)

    logs = list(session.exec(select(AuditLog).where(AuditLog.target_table != "entry")))
    tables = [(x.target_table, x.action) for x in logs]
    assert ("member", "update") in tables
    assert ("member", "password") in tables
    assert ("category", "create") in tables and ("category", "update") in tables
    assert ("setting", "update") in tables
    for x in logs:
        blob = str(x.before_json) + str(x.after_json)
        assert "password_hash" not in blob and "avatar'" not in blob


def test_chunked_oversized_body_is_413_too(client: TestClient) -> None:
    """没有 Content-Length 的分块上传，超限时原来回的是 400「解析请求体出错」。"""

    def chunks():
        for _ in range(3):
            yield b"x" * (512 * 1024)

    r = client.post("/api/entries", content=chunks(), headers={"content-type": "application/json"})
    assert r.status_code == 413
    assert r.json()["code"] == "payload_too_large"


def test_login_throttle_holds_under_concurrency(client: TestClient, tmp_path) -> None:  # noqa: ANN001
    """并发发一批错密码，原来先查后记，一批全部真的去验了密码。

    跑在真文件库上，每个请求一条自己的连接（和线上一样）。原来用的是测试那套内存库：
    StaticPool 只有一条连接，十几个线程同时读它偶尔会读出半截行（'' 不是合法的 lang），
    十次里红一次 —— 那测的是 sqlite3 的线程安全，不是节流
    """
    from concurrent.futures import ThreadPoolExecutor

    from sqlmodel import Session, SQLModel, create_engine

    from app.db import get_session
    from app.main import app

    engine = create_engine(f"sqlite:///{tmp_path / 'login.db'}", connect_args={"check_same_thread": False})
    SQLModel.metadata.create_all(engine)

    def per_request():  # noqa: ANN202
        with Session(engine) as s:
            yield s

    app.dependency_overrides[get_session] = per_request

    def attempt(_):  # noqa: ANN001, ANN202
        return client.post("/api/auth/login", json={"name": "a", "password": "wrong"}).status_code

    with ThreadPoolExecutor(max_workers=12) as pool:
        codes = list(pool.map(attempt, range(24)))
    engine.dispose()
    assert codes.count(401) <= 5
    assert codes.count(429) >= 19


def test_confirm_amount_rejects_bool(client: TestClient, auth, members) -> None:
    r = client.post(
        "/api/bill/confirm",
        json={"from_id": members[1].id, "to_id": members[0].id, "amount": True, "expect_left": 0},
        headers=auth,
    )
    assert r.status_code == 422


def test_tilde_user_backup_path_is_400_not_500(client: TestClient, auth) -> None:
    r = client.put("/api/settings/backup_path", json={"value": "~nosuchuser_zz/backups"}, headers=auth)
    assert r.status_code == 400


def test_a_login_flood_with_random_names_does_not_starve_everyone_else(tmp_path, monkeypatch) -> None:  # noqa: ANN001
    """换着登录名刷 /api/auth/login：节流按「机器+名字」记，换名字每次都是新的一路，
    每次都真跑一遍 bcrypt（查无此人也跑 dummy hash）。原来登录是同步路由，和所有同步路由
    共用 40 个线程，被刷时已登录的人看账单也要排几秒的队。

    现在同时最多 LOGIN_CONCURRENCY 个登录在验密码，别的请求不受影响
    """
    import asyncio
    import datetime as dt
    import threading
    import time
    import uuid

    import httpx
    from sqlmodel import Session, SQLModel, create_engine

    from app import auth as auth_mod
    from app.db import get_session
    from app.main import app
    from app.models import Member
    from app.routers.auth import LOGIN_CONCURRENCY

    engine = create_engine(f"sqlite:///{tmp_path / 'flood.db'}", connect_args={"check_same_thread": False})
    SQLModel.metadata.create_all(engine)
    with Session(engine) as s:
        a = Member(name="a", display_name="A", joined_on=dt.date(2026, 1, 1),
                   password_hash=auth_mod.hash_password("pw123456"))
        s.add(a)
        s.commit()
        s.refresh(a)
        token = auth_mod.make_token(a)

    def per_request():  # noqa: ANN202
        with Session(engine) as s:
            yield s

    lock = threading.Lock()
    seen = {"now": 0, "max": 0}

    def slow_verify(_pw: str, _hash: str) -> bool:
        with lock:
            seen["now"] += 1
            seen["max"] = max(seen["max"], seen["now"])
        time.sleep(0.2)
        with lock:
            seen["now"] -= 1
        return False

    monkeypatch.setattr(auth_mod, "verify_password", slow_verify)

    async def flood():  # noqa: ANN202
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t") as c:
            logins = [
                asyncio.create_task(c.post("/api/auth/login",
                                           json={"name": uuid.uuid4().hex[:12], "password": "wrong"}))
                for _ in range(20)
            ]
            await asyncio.sleep(0.05)
            t0 = time.monotonic()
            me = await c.get("/api/auth/me", headers={"Authorization": f"Bearer {token}"})
            took = time.monotonic() - t0
            codes = [r.status_code for r in await asyncio.gather(*logins)]
        return codes, me.status_code, took

    app.dependency_overrides[get_session] = per_request
    try:
        codes, me_code, took = asyncio.run(flood())
    finally:
        app.dependency_overrides.pop(get_session, None)
        engine.dispose()
    assert codes == [401] * 20
    assert seen["max"] <= LOGIN_CONCURRENCY, seen
    assert me_code == 200 and took < 1.0, took


def test_uploads_only_get_the_big_body_limit_with_a_valid_token(client: TestClient, auth, members) -> None:
    """头像、图标两条上传路径放宽到 16MB，原来不看有没有登录：FastAPI 先把整个体收完
    （超 1MB 的落临时文件）才轮到鉴权回 401。现在没带、或带了伪造 token 的一律按 1MB 卡"""
    big = {"file": ("a.png", b"x" * (2 * 1024 * 1024), "image/png")}
    for url in (f"/api/members/{members[0].id}/avatar", "/api/appearance/icon"):
        for headers in ({}, {"Authorization": "Bearer garbage"}):
            r = client.post(url, files=big, headers=headers)
            assert r.status_code == 413, (url, headers, r.status_code)
            assert r.json()["code"] == "payload_too_large"
    # 登录了的照样能走到自己那道闸，拿到带上限的那句话
    r = client.post(f"/api/members/{members[0].id}/avatar", files=big, headers=auth)
    assert r.status_code == 413 and r.json()["code"] == "avatar_too_big"


def test_create_member_does_not_reveal_names_without_password(client: TestClient, auth, members) -> None:
    """不带合格密码先 400：原来查重排在前面，按 409 / 400 就能把别人的登录名试出来，不建人也不留痕。
    猜中的名字带合格密码照样 409 —— 唯一性本身挡不住，但猜错的那些会真建出人、写进审计"""
    taken = members[1].name
    r = client.post("/api/members", json={"name": taken}, headers=auth)
    assert r.status_code == 400 and r.json()["code"] == "member_needs_password"
    r = client.post("/api/members", json={"name": taken, "password": "12"}, headers=auth)
    assert r.status_code == 400 and r.json()["code"] == "password_too_short"
    r = client.post("/api/members", json={"name": taken, "password": "pw123456"}, headers=auth)
    assert r.status_code == 409 and r.json()["code"] == "name_taken"


def test_backup_path_can_only_leave_home_from_the_server(client: TestClient, auth, session, tmp_path) -> None:
    """网页上只许留在 backend/backups 里、或者原样存回现在的值：服务多半是 root 跑的，
    放开的话一张 token 就能让它往任意位置写整本账。拒的时候给出能照抄的命令"""
    from app.services import settings as settings_svc

    put = lambda v: client.put("/api/settings/backup_path", json={"value": v}, headers=auth)  # noqa: E731
    now = settings_svc.get(session, "backup_path")          # conftest 指到 tmp 的那个，不在默认目录里
    outside = str(tmp_path / "it's here")
    for v in (outside, "../elsewhere", "./backups/../data", "./backups2"):
        r = put(v)
        assert r.status_code == 403 and r.json()["code"] == "backup_path_locked", v
    assert settings_svc.get(session, "backup_path") == now
    import shlex
    assert shlex.split(put(outside).json()["detail"]["command"])[-2:] == ["tools.backup_dir", outside]

    assert put(now).status_code == 200, "没改就不该拦"
    assert put("./backups").status_code == 200
    assert put("./backups/2026").status_code == 200
    assert put(now).status_code == 403, "离开之后就回不去了，得上服务器"


def test_colors_and_icons_with_a_trailing_newline_are_refused(client: TestClient, auth, members) -> None:
    """re.match 配 $ 会放过结尾的换行"""
    assert client.patch(f"/api/members/{members[0].id}", json={"color": "#112233\n"}, headers=auth).status_code == 400
    assert client.post("/api/categories", json={"name": "x", "color": "#112233\n"}, headers=auth).status_code == 400
    assert client.post("/api/categories", json={"name": "x", "icon": "home\n"}, headers=auth).status_code == 400


def test_renewing_gives_a_full_length_token(client: TestClient, auth, members, session) -> None:
    """满 90 天所有人被踢，正在天天用的也一样 —— 没过期就能换一张从现在算起的"""
    import datetime as dt

    import jwt

    from app import auth as auth_mod

    me = members[0]
    now = dt.datetime.now(dt.timezone.utc)
    claims = {"sub": str(me.id), "pw": auth_mod.session_tag(me), "iat": now - dt.timedelta(days=89)}
    sign = lambda exp: {"Authorization": "Bearer " + jwt.encode(  # noqa: E731
        {**claims, "exp": exp}, auth_mod.SECRET, algorithm=auth_mod.ALGORITHM)}
    old = sign(now + dt.timedelta(days=1))
    r = client.post("/api/auth/renew", headers=old)
    assert r.status_code == 200 and list(r.json()) == ["token"]
    left = jwt.decode(r.json()["token"], auth_mod.SECRET, algorithms=[auth_mod.ALGORITHM])["exp"] - now.timestamp()
    assert left > (auth_mod.TOKEN_DAYS - 1) * 86400
    assert client.get("/api/auth/me", headers={"Authorization": f"Bearer {r.json()['token']}"}).json()["id"] == me.id

    assert client.post("/api/auth/renew", headers=sign(now - dt.timedelta(seconds=5))).status_code == 401, "过期的不续"
    assert client.post("/api/auth/renew").status_code == 401
    # 改过密码：之前发的那张不能靠续期活下来
    client.patch(f"/api/members/{me.id}", json={"password": "newpass1", "old_password": "pw123456"}, headers=auth)
    assert client.post("/api/auth/renew", headers=old).status_code == 401


def test_an_unrecognised_reverse_proxy_is_called_out_once(session, members, monkeypatch) -> None:
    """反代的地址没告诉后端：来源全是反代，节流按名字锁人。照真实部署那样套上 uvicorn 认反代的那一层"""
    from uvicorn.middleware.proxy_headers import ProxyHeadersMiddleware

    from app.db import get_session
    from app.main import app
    from app.routers import auth as auth_router

    said: list[str] = []

    class Log:
        def warning(self, msg: str, *args) -> None:  # noqa: ANN002
            said.append(msg % args)

    monkeypatch.setattr(auth_router, "log", Log())
    monkeypatch.setattr(auth_router, "_proxy_warned", False)
    monkeypatch.setitem(app.dependency_overrides, get_session, lambda: session)

    def login(peer: str, trusted: str, forwarded: str | None = "203.0.113.9") -> None:
        c = TestClient(ProxyHeadersMiddleware(app, trusted_hosts=trusted), client=(peer, 5000))
        c.post("/api/auth/login", json={"name": "a", "password": "x"},
               headers={"x-forwarded-for": forwarded} if forwarded else {})

    login("172.18.0.1", "127.0.0.1,::1,172.16.0.0/12")
    login("127.0.0.1", "127.0.0.1,::1")
    login("192.168.1.20", "127.0.0.1", forwarded=None)       # 家里直连，没有反代
    login("8.8.4.4", "127.0.0.1")                            # 外网直连、自己伪造的头：配了也没用
    assert said == [], "认了反代的、没有反代的都不该说"
    login("172.18.0.1", "127.0.0.1,::1")
    login("172.18.0.1", "127.0.0.1,::1")
    assert len(said) == 1 and "172.18.0.1" in said[0] and "FORWARDED_ALLOW_IPS" in said[0]
