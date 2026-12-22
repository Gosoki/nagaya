"""数据库连接 —— SQLite + WAL。

WAL 让「一个人在手机上记账」和「另一个人在电脑上看账单」不互相阻塞。
外键约束 SQLite 默认是**关着**的，必须每条连接显式打开，否则 entry_share
指向一个不存在的 entry 都不会报错。
"""

from __future__ import annotations

import os
from collections.abc import Iterator
from pathlib import Path

from fastapi import Depends
from sqlalchemy import event
from sqlalchemy.engine import Engine
from sqlmodel import Session, create_engine

DB_PATH = Path(os.getenv("NAGAYA_DB", Path(__file__).parents[1] / "data" / "nagaya.db"))
DATABASE_URL = f"sqlite:///{DB_PATH}"

# 新建的文件只给自己读写。run.sh 里那句 umask 管不到先于它建库的入口 ——
# 照 README 先跑 tools.add_member 的话，账本（含密码哈希）就是 0644，
# 而 SQLite 之后建的 -wal/-shm 照抄主库的权限，从此一直是别人可读。每个入口都 import 这里
os.umask(0o077)
DB_PATH.parent.mkdir(parents=True, exist_ok=True)

engine = create_engine(
    DATABASE_URL,
    echo=False,
    connect_args={"check_same_thread": False},
    # 常驻 1 条，忙的时候最多再开 4 条。默认是常驻 5 条、最多 15 条 —— 每条都揣着
    # 自己的页缓存和表结构，开了就不还。三个人的账本同一时刻真在查库的也就一两个请求；
    # 而且 SQLite 同一时刻只许一个人写，多开的连接只是在排队抢锁（实测连接少了反而快）
    pool_size=1,
    max_overflow=4,
)


@event.listens_for(Engine, "connect")
def _sqlite_pragmas(dbapi_connection, connection_record) -> None:
    cur = dbapi_connection.cursor()
    cur.execute("PRAGMA journal_mode=WAL")
    cur.execute("PRAGMA foreign_keys=ON")   # 默认是 OFF，不打开等于没有外键
    # FULL 不是 NORMAL：WAL 下 NORMAL 只在 checkpoint 时落盘，已经回了 201 的账还躺在
    # 系统的页缓存里 —— 宿主机断电、内核崩溃、虚拟机被硬重启，最近几秒到半分钟记的账
    # 会悄悄回滚，而手机上早把草稿删了，谁也不知道少了几笔。FULL 每次提交多一次 fsync，
    # 三个人的写入量感觉不到（进程崩溃、容器重启本来就不丢，丢的只是断电那一种）
    cur.execute("PRAGMA synchronous=FULL")
    # 两个人同时写时先等一会儿再说。不设的话 SQLite 立刻抛 "database is locked"，
    # 而那对用户来说就是记账随机失败一次，重试又好了 —— 最难查的那种
    cur.execute("PRAGMA busy_timeout=5000")
    cur.close()


def get_session() -> Iterator[Session]:
    with Session(engine) as session:
        yield session


def get_snapshot(session: Session = Depends(get_session)) -> Session:
    """给「一次请求里要查好几条、几条之间还得对得上」的读接口用：整个请求看同一瞬间的账本。

    pysqlite 要到第一条增删改才发 BEGIN，光读的请求里每条 SELECT 各看各的最新状态。
    账单要查十来条，别人正好在中间存了一笔，就会数到他垫的钱、没数到分摊，算出一本
    不平的账 —— GET /api/bill 直接 500，账其实是好的（三个人压着写时约 8% 的请求会撞上）。
    显式 BEGIN 之后，WAL 从第一条 SELECT 起就只给看那一刻的样子；它不挡别人写。

    **只给不写库的接口用**：拿着旧快照再去写，别人这中间提交过的话 SQLite 立刻报 locked，
    busy_timeout 也不等。随请求结束时 Session 关闭一起回滚。
    """
    session.connection().exec_driver_sql("BEGIN")
    return session
