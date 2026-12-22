"""测试用的干净数据库。每个用例一个内存库，互不污染。"""

from __future__ import annotations

import os
import tempfile

# 测试一律不碰 data/nagaya.db：spa._index()、manifest、test_ops 直接用模块级 engine，
# 不改这里就会连上真库（生产机上跑一次就是生产库），库不在时还会在 data/ 旁边建空库和 .secret。
# 强制覆盖，不用 setdefault：shell 里 export 了真库路径也不能被沿用
os.environ["NAGAYA_DB"] = os.path.join(tempfile.mkdtemp(prefix="nagaya-test-"), "nagaya.db")

import datetime as dt  # noqa: E402

import pytest
from sqlalchemy.pool import StaticPool
from sqlmodel import Session, SQLModel, create_engine

from fastapi.testclient import TestClient

from app.auth import hash_password
from app.db import get_session, get_snapshot
from app.main import app as fastapi_app
from app.models import Member
from app.services import settings as settings_svc
from app.services.settings import seed_settings


@pytest.fixture(scope="session", autouse=True)
def _scratch_module_db():
    """给上面那个临时库建表、写默认设置：走模块级 engine 的那几条（首页、manifest）要读 setting。
    跑完连目录一起删"""
    import shutil

    from app import models  # noqa: F401  确保表都注册进 metadata
    from app.db import DB_PATH, engine

    SQLModel.metadata.create_all(engine)
    with Session(engine) as s:
        seed_settings(s)
    yield
    engine.dispose()
    shutil.rmtree(DB_PATH.parent, ignore_errors=True)


@pytest.fixture(autouse=True)
def _fresh_login_throttle():
    """登录节流记在进程内存里 —— 每条用例从零开始，别让上一条的失败次数漏过来。"""
    from app.routers import auth as auth_router

    auth_router._fails.clear()
    yield
    auth_router._fails.clear()


@pytest.fixture
def session(tmp_path):
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    SQLModel.metadata.create_all(engine)
    with Session(engine) as s:
        seed_settings(s)
        # **备份目录一律指到 tmp。** 不指的话默认是 backend/backups/ ——
        # 用户真备份放在那儿，而任何一条忘了设 backup_path 的用例都会往里写，
        # 假备份和真备份同名同形混在一起，「恢复最新那份」就会盖错东西。
        # 这不是假想：审计的 agent 跑探测时就往里塞了 13 份 5MB 的垃圾
        settings_svc.set_(s, "backup_path", str(tmp_path / "backups"))
        yield s


@pytest.fixture
def members(session: Session) -> list[Member]:
    """三个室友，2026-01-01 一起入住。"""
    rows = [
        Member(name="a", display_name="A", display_order=0, joined_on=dt.date(2026, 1, 1)),
        Member(name="b", display_name="B", display_order=1, joined_on=dt.date(2026, 1, 1)),
        Member(name="c", display_name="C", display_order=2, joined_on=dt.date(2026, 1, 1)),
    ]
    for m in rows:
        session.add(m)
    session.commit()
    for m in rows:
        session.refresh(m)
    return rows


@pytest.fixture
def client(session: Session):
    def _session():
        # 生产上每个请求一个 Session，被拒的请求关掉时整个回滚。这里所有请求共用一个 ——
        # 不在出错时回滚的话，一个 400 留下的半截（create_entry 在分摊之前已经 flush 了那笔）
        # 会被下一个请求顺手提交：同一个用例里先 400 再出账，就撞上一笔不存在的幽灵账
        try:
            yield session
        except Exception:
            session.rollback()
            raise

    fastapi_app.dependency_overrides[get_session] = _session
    # 共用一个 Session 时它多半已经在事务里，再 BEGIN 会报错。真的那条在 test_bill 里用文件库测
    fastapi_app.dependency_overrides[get_snapshot] = _session
    yield TestClient(fastapi_app)   # 不用 with：避免触发 lifespan 去建真实的库
    fastapi_app.dependency_overrides.clear()


@pytest.fixture
def auth(client: TestClient, session: Session, members: list[Member]) -> dict[str, str]:
    """以 A 的身份登录，返回请求头。"""
    a = members[0]
    a.password_hash = hash_password("pw123456")
    session.add(a)
    session.commit()
    r = client.post("/api/auth/login", json={"name": "a", "password": "pw123456"})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['token']}"}
