"""表结构迁移（Alembic）。D18：录真账之前切过来，从此加字段不再弄坏老库和老备份。"""

from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest
from alembic import command
from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from sqlalchemy import create_engine, inspect
from sqlmodel import SQLModel

from app import migrate
from tools.restore import _upgraded_copy


def _version(path: Path) -> str | None:
    con = sqlite3.connect(path)
    try:
        return con.execute("select version_num from alembic_version").fetchone()[0]
    finally:
        con.close()


def test_migrations_build_exactly_the_models(tmp_path: Path) -> None:
    """**改了模型就得写迁移。** 这一条在，漏写的那天测试就红。

    从空库一路升到最新，和模型逐表逐列逐索引比 —— 一处对不上都不行。
    怎么写迁移见 alembic/versions/README.md。
    """
    db = tmp_path / "fresh.db"
    assert migrate.upgrade(db) is None, "空库没东西可拍"
    assert _version(db) == migrate.head()
    with create_engine(f"sqlite:///{db}").connect() as conn:
        diff = compare_metadata(MigrationContext.configure(conn, opts={"compare_type": True}),
                                SQLModel.metadata)
    assert diff == [], f"模型和迁移对不上（是不是改了 models.py 没写迁移？）：{diff}"


def _legacy(tmp_path: Path) -> Path:
    """切 Alembic 之前的库：create_all 建的，没有 alembic_version"""
    db = tmp_path / "legacy.db"
    engine = create_engine(f"sqlite:///{db}")
    SQLModel.metadata.create_all(engine)
    engine.dispose()
    return db


def test_a_create_all_ledger_is_refused_with_a_reason(tmp_path: Path) -> None:
    """2026-09-23 把迁移合成了一份基线，旧格式的库不再接管。

    拒绝要说清为什么；不许先拍快照（反正升不了），也不许动它一个字节
    """
    db = _legacy(tmp_path)
    before = db.read_bytes()
    with pytest.raises(migrate.SchemaDrift, match="旧格式"):
        migrate.upgrade(db)
    assert db.read_bytes() == before
    assert not list(tmp_path.glob("before-migrate-*"))


def test_a_ledger_missing_columns_refuses_to_start(tmp_path: Path) -> None:
    """版本号对、却缺列的库 —— 别起来，说清楚缺了什么。起来了、查到那一列才 500 更糟"""
    db = tmp_path / "x.db"
    migrate.upgrade(db)
    con = sqlite3.connect(db)
    con.execute("alter table category drop column same_as_last")
    con.commit()
    con.close()
    with pytest.raises(migrate.SchemaDrift, match="category.same_as_last"):
        migrate.upgrade(db)


def test_restore_takes_a_current_backup_but_not_a_newer_or_legacy_one(tmp_path: Path) -> None:
    """现在这版的备份照装（升的是拷贝，原件不动）；更新的代码做的、切 Alembic 之前的，拦下"""
    ok = tmp_path / "ok.db"
    migrate.upgrade(ok)
    before = ok.read_bytes()
    ready = _upgraded_copy(ok)
    assert _version(ready) == migrate.head()
    assert ok.read_bytes() == before, "升的是拷贝，备份原件一个字节都不许动"
    assert not Path(str(ready) + "-wal").exists() or Path(str(ready) + "-wal").stat().st_size == 0, \
        "升级写的东西不许还躺在 -wal 里 —— 接下来只拷主文件"

    newer = tmp_path / "newer.db"
    migrate.upgrade(newer)
    con = sqlite3.connect(newer)
    con.execute("update alembic_version set version_num = 'ffff'")
    con.commit()
    con.close()
    with pytest.raises(Exception, match="ffff"):
        _upgraded_copy(newer)

    with pytest.raises(migrate.SchemaDrift, match="旧格式"):
        _upgraded_copy(_legacy(tmp_path))


def test_a_failing_upgrade_does_not_pile_up_snapshots(tmp_path: Path, monkeypatch) -> None:  # noqa: ANN001
    """升级在这本账上失败 → 服务一遍遍重启（Docker 的 restart: unless-stopped 就会这样）。

    每次开机都先拍一整份的话，盘迟早写满。库没动过就只留一张；
    库比代码新（代码回滚了）根本升不了，一张都不拍
    """
    db = tmp_path / "x.db"
    migrate.upgrade(db)
    con = sqlite3.connect(db)
    con.execute("insert into memo (title, body, display_order, created_at, updated_at) "
                "values ('x', '', 0, '2026-01-01 00:00:00', '2026-01-01 00:00:00')")
    con.commit()
    con.close()

    def boom(*_a, **_k) -> None:
        raise RuntimeError("迁移在这本账上失败")

    # 假装代码里多了一个新版本，而它在这本账上跑不过去。
    # 版本号得比**真实的**最新版本还新（真加了 0002 之后，写死 "0002" 就等于没有新版本）
    monkeypatch.setattr(migrate, "head", lambda: "9999")
    monkeypatch.setattr(migrate.command, "upgrade", boom)
    for _ in range(3):
        with pytest.raises(RuntimeError):
            migrate.upgrade(db)
    shots = list(tmp_path.glob("before-migrate-*"))
    assert len(shots) == 1 and shots[0].suffix == ".db" and shots[0].stat().st_size > 0
    monkeypatch.undo()

    newer = tmp_path / "sub" / "newer.db"
    newer.parent.mkdir()
    migrate.upgrade(newer)
    con = sqlite3.connect(newer)
    con.execute("update alembic_version set version_num = 'ffff'")
    con.commit()
    con.close()
    with pytest.raises(migrate.SchemaDrift, match="ffff"):
        migrate.upgrade(newer)
    assert not list(newer.parent.glob("before-migrate-*"))


def test_a_failed_upgrade_leaves_nothing_half_built(tmp_path: Path, monkeypatch) -> None:
    """升级在一个事务里：迁移建了表之后失败，那张表也得一起退回去。

    pysqlite 默认不把 CREATE / ALTER 包进事务 —— 原来回滚之后半截的表还在，
    下次开机就是「table already exists」，从此起不来
    """
    def half_then_fail(cfg, _rev) -> None:  # noqa: ANN001
        cfg.attributes["connection"].exec_driver_sql("CREATE TABLE half_built (id INTEGER)")
        raise RuntimeError("迁移中途失败")

    monkeypatch.setattr(migrate.command, "upgrade", half_then_fail)
    db = tmp_path / "x.db"
    with pytest.raises(RuntimeError):
        migrate.upgrade(db, snapshot=False)
    engine = create_engine(f"sqlite:///{db}")
    assert "half_built" not in inspect(engine).get_table_names()
    engine.dispose()



def _at_baseline(db: Path) -> None:
    """建一个停在基线 0001 的库（之后的迁移一个都没跑）"""
    engine = migrate._engine(db)
    try:
        with engine.connect() as conn, conn.begin():
            command.upgrade(migrate._config(conn), "0001")
    finally:
        engine.dispose()


#: 基线 0001 的表结构已经冻结，这些 SQL 永远对得上。每张表都有行，被多表外键引用的 member 尤其要有
_BASELINE_ROWS = """
insert into member (id, name, display_name, color, display_order, joined_on, left_on, password_hash,
                    lang, avatar, avatar_version, created_at) values
  (3, 'a', 'A', '#5c6bc0', 0, '2026-01-01', null, 'h-a', 'zh', x'0102', 2, '2026-01-01 00:00:00'),
  (7, 'b', 'B', '#26a69a', 1, '2026-01-01', '2026-08-31', 'h-b', 'ja', null, 0, '2026-01-02 00:00:00');
insert into setting (key, value_json, updated_at) values ('remainder_to', '"order"', '2026-01-01 00:00:00');
insert into app_icon (id, png, updated_at) values (1, x'89504e47', '2026-01-01 00:00:00');
insert into audit_log (id, at, member_id, action, target_table, target_id, before_json, after_json) values
  (1, '2026-01-03 00:00:00', 7, 'create', 'entry', 9, null, '{"amount_jpy": 1000}');
insert into category (id, name, icon, color, default_rule_json, monthly, display_order, archived,
                      default_payer_id, same_as_last, note) values
  (5, '房租', 'home', '#5c6bc0', '{"mode": "ratio", "equal_weight": 1}', 1, 0, 0, 7, 1, '隔月收');
insert into member_pref (member_id, key, value, updated_at) values (3, 'scheme', 'dark', '2026-01-01 00:00:00');
insert into memo (id, title, body, display_order, created_at, updated_at, created_by) values
  (2, '备忘', '正文', 0, '2026-01-01 00:00:00', '2026-01-01 00:00:00', 3);
insert into statement (id, label, cut_at, covers_from, covers_to, cut_by, snapshot_json) values
  (4, '一月', '2026-02-01 00:00:00', '2026-01-01', '2026-01-31', 3, '{"x": 1}');
insert into entry (id, kind, date, title, amount_jpy, category_id, payer_id, to_member_id, statement_id,
                   split_rule_json, note, created_by, created_at, updated_at, version, deleted_at) values
  (9, 'expense', '2026-01-10', '房租', 1001, 5, 7, null, 4, '{"mode": "ratio", "equal_weight": 1}',
   '', 3, '2026-01-10 00:00:00', '2026-01-10 00:00:00', 2, null),
  (10, 'settlement', '2026-01-20', '', 500, null, 3, 7, null, null, '', 7,
   '2026-01-20 00:00:00', '2026-01-20 00:00:00', 1, '2026-01-21 00:00:00');
insert into entry_share (id, entry_id, member_id, amount_jpy) values (11, 9, 3, 501), (12, 9, 7, 500);
insert into request_key (key, entry_id, created_at) values ('k-0123456789', 9, '2026-01-10 00:00:00');
"""


def _rows(con: sqlite3.Connection, table: str, cols: list[str] | None = None) -> tuple[list[str], list]:
    cur = con.execute(f"select {', '.join(cols) if cols else '*'} from {table}")
    names = [d[0] for d in cur.description]
    return names, sorted(cur.fetchall(), key=repr)


def test_upgrading_a_ledger_with_data_keeps_every_row(tmp_path: Path) -> None:
    """停在基线 0001、库里有账，再升到最新：每张表的每一行、每个老列的值原样不变。

    batch_alter_table 会整表重建（member 被七张表外键引用），改名会被 autogenerate 认成删加 ——
    行还在、外键也对得上、列也不缺，只是某一列的值没了：开机那几道核对都看不出来，只有这条能抓到。
    以后的迁移要改名或搬数据，往 _BASELINE_ROWS 和这里补上对应的行和断言
    """
    db = tmp_path / "old.db"
    _at_baseline(db)
    con = sqlite3.connect(db)
    con.executescript(_BASELINE_ROWS)
    con.commit()
    tables = [r[0] for r in con.execute(
        "select name from sqlite_master where type='table' and name != 'alembic_version'")]
    before = {t: _rows(con, t) for t in tables}
    con.close()
    assert all(rows for _, rows in before.values()), "每张表都得有行，否则那张表没测到"

    migrate.upgrade(db, snapshot=False)   # 里面已在事务里跑 foreign_key_check，对不上就抛

    assert _version(db) == migrate.head()
    con = sqlite3.connect(db)
    try:
        for t, (cols, rows) in before.items():
            # 只比 0001 就有的列：后面的迁移新加的列不进比较，加列不会让它误红
            assert _rows(con, t, cols)[1] == rows, f"{t} 升级后数据变了"
        assert con.execute("PRAGMA foreign_key_check").fetchall() == []
        assert con.execute("select id, away from member order by id").fetchall() == [(3, 0), (7, 0)], \
            "0002 新列取 server_default"
    finally:
        con.close()


def test_review_ack_can_be_taken_back_down(tmp_path: Path) -> None:
    """退回 0002 再升上来：别的表一行不动。"""
    db = tmp_path / "x.db"
    _at_baseline(db)
    con = sqlite3.connect(db)
    con.executescript(_BASELINE_ROWS)
    con.close()
    migrate.upgrade(db, snapshot=False)

    def dump() -> dict:
        con = sqlite3.connect(db)
        try:
            tables = [r[0] for r in con.execute("select name from sqlite_master where type='table'")]
            return {t: _rows(con, t) for t in tables if t != "alembic_version"}
        finally:
            con.close()

    full = dump()
    engine = migrate._engine(db)
    with engine.connect() as conn, conn.begin():
        command.downgrade(migrate._config(conn), "0002")
    engine.dispose()
    assert _version(db) == "0002"
    # 退到 0002，后面的 0004（entry.rotate_seed）也跟着退：只比 entry 剩下的那些列
    con = sqlite3.connect(db)
    left = [r[1] for r in con.execute("pragma table_info(entry)")]
    con.close()
    assert "rotate_seed" not in left
    cols, rows = full["entry"]
    kept = [c for c in cols if c in left]
    entry = (kept, [tuple(r[cols.index(c)] for c in kept) for r in rows])
    assert dump() == {t: rows for t, rows in full.items() if t != "review_ack"} | {"entry": entry}
    migrate.upgrade(db, snapshot=False)
    assert dump() == full


def test_the_pre_upgrade_snapshot_is_named_in_jst(tmp_path: Path, monkeypatch) -> None:  # noqa: ANN001
    """快照名里的时间按 JST，和日常备份同一个钟。原来取服务器本地时区：Docker 默认 UTC，
    名字和备份差 9 小时，照名字挑升级前快照回退时容易挑错"""
    import datetime as dt
    import re
    import time

    from app.models import JST

    db = tmp_path / "old.db"
    _at_baseline(db)
    monkeypatch.setenv("TZ", "UTC")
    time.tzset()
    try:
        shot = migrate.upgrade(db)
    finally:
        monkeypatch.undo()
        time.tzset()
    m = re.search(r"before-migrate-0001-(\d{8}-\d{6})\.db$", shot or "")
    assert m, shot
    named = dt.datetime.strptime(m.group(1), "%Y%m%d-%H%M%S").replace(tzinfo=JST)
    assert abs((dt.datetime.now(JST) - named).total_seconds()) < 60, named
