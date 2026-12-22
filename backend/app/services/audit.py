"""留痕 —— 审计日志只在这里写。

一笔账的记、改、删、恢复，出账，以及成员、分类、设置这类会影响分钱的配置，
改动前后各拍一张快照进 audit_log。都不 commit：跟着调用方的那次事务一起落库。

**账目快照的形状只在 entry_snapshot 一处拼。** 账单上「出账后被改过」
（bill._really_changed）是拿一笔账现在的样子，和它出账后第一条审计的 before 逐键比的，
两边必须同形 —— 给快照加一个键、忘了改另一边，所有出账后被碰过的账都会被判成
「改过了」，已经发出去的账单一直挂着那句话。
"""

from __future__ import annotations

import json
from typing import Any

from sqlmodel import Session, SQLModel, select

from app.models import AuditLog, Entry, EntryShare, now_utc


def entry_snapshot(entry: Entry, shares: dict[str, int]) -> dict[str, Any]:
    """一笔账的快照：字段本身，加上每人分摊多少（键是字符串形式的成员 id，放在最后）。"""
    # 轮转种子不进快照：老快照里没有这个键，进了的话出过账的单子会全被判成「改过了」。
    # 它的结果（每人多少円）就在 shares 里
    return entry.model_dump(mode="json", exclude={"rotate_seed"}) | {"shares": shares}


def snapshot(session: Session, entry: Entry) -> dict[str, Any]:
    """从库里取这笔账此刻的分摊，拍一张快照。"""
    shares = session.exec(select(EntryShare).where(EntryShare.entry_id == entry.id)).all()
    return entry_snapshot(entry, {str(s.member_id): s.amount_jpy for s in shares})


#: 改动记录里列给人看的字段。version / updated_at 每动一次都变，statement_id 是出账打上的，都不是人改的
_HISTORY_FIELDS = ("amount_jpy", "payer_id", "to_member_id", "category_id", "date", "title", "note", "kind")


def entry_history(session: Session, entry_id: int) -> list[dict[str, Any]]:
    """这笔账谁在什么时候改了什么，从旧到新。记下那一条 changes 是空的；
    改动里一样看得见的都没有（只动了 version 之类）的不列。"""
    rows = session.exec(
        select(AuditLog)
        .where(
            AuditLog.target_table == "entry",
            AuditLog.target_id == entry_id,
            AuditLog.action.in_(["create", "update", "delete", "restore"]),
        )
        .order_by(AuditLog.id)
    )
    out = []
    for a in rows:
        changes = []
        if a.action == "update":
            changes = _changes(a.before_json or {}, a.after_json or {})
            if not changes:
                continue
        elif a.action != "create":
            gone = a.action == "delete"
            changes = [{"field": "deleted", "before": not gone, "after": gone}]
        out.append({"at": a.at, "member_id": a.member_id, "action": a.action, "changes": changes})
    return out


def _changes(was: dict[str, Any], now: dict[str, Any]) -> list[dict[str, Any]]:
    out = [
        {"field": f, "before": was.get(f), "after": now.get(f)}
        for f in _HISTORY_FIELDS if was.get(f) != now.get(f)
    ]
    old, new = was.get("shares") or {}, now.get("shares") or {}
    # 没有那一行和担 0 是一回事
    moved = [m for m in dict.fromkeys([*old, *new]) if old.get(m, 0) != new.get(m, 0)]
    if moved:
        out.append({"field": "shares", "before": {m: old.get(m, 0) for m in moved},
                    "after": {m: new.get(m, 0) for m in moved}})
    return out


def write(
    session: Session,
    actor_id: int | None,
    action: str,
    table: str,
    target_id: int | None,
    before: dict[str, Any] | None,
    after: dict[str, Any] | None,
) -> None:
    session.add(
        AuditLog(
            at=now_utc(),
            member_id=actor_id,
            action=action,
            target_table=table,
            target_id=target_id,
            before_json=before,
            after_json=after,
        )
    )


def config(
    session: Session,
    actor_id: int | None,
    action: str,
    table: str,
    target_id: int | None,
    before: SQLModel | dict[str, Any] | None,
    after: SQLModel | dict[str, Any] | None,
    *,
    drop: tuple[str, ...] = (),
) -> None:
    """成员、分类、设置这类**会影响分钱的配置**也留痕。

    原来审计只盖 entry：谁把房租的默认分摊改了、谁把某人的搬出日往前挪了一个月、
    谁把「余数归谁」换了 —— 这些都会让之后的每一笔账换一种分法，却查不到是谁动的。
    `drop` 里的字段不进日志（密码哈希、头像这种）。
    """

    def plain(x: SQLModel | dict[str, Any] | None) -> dict[str, Any] | None:
        if x is None:
            return None
        # 先排除再序列化：头像是二进制，交给 JSON 序列化会直接抛错
        data = json.loads(x.model_dump_json(exclude=set(drop))) if isinstance(x, SQLModel) else dict(x)
        for key in drop:
            data.pop(key, None)
        return data

    write(session, actor_id, action, table, target_id, plain(before), plain(after))
