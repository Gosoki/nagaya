"""账本核心操作 —— 一笔账的记、改、删、恢复，算余额，写审计。

这里是唯一允许写 entry_share 的地方。别处要算钱，一律读快照。
"""

from __future__ import annotations

import datetime as dt
import math
from collections import defaultdict
from fractions import Fraction
from typing import Any, Iterable, Sequence

from sqlalchemy import func, union_all
from sqlalchemy import update as sa_update
from sqlmodel import Session, select

from app.core.rules import _prune_rule, expand, mkey, named_members, participants, pick_rule, skip_members
from app.core.rotate import drift, pick_seed
from app.core.split import split
from app.models import (
    Category,
    Entry,
    EntryKind,
    EntryShare,
    Member,
    RequestKey,
    Statement,
    now_utc,
    today_jst,
)
from app.services import audit
from app.services import settings as settings_svc


#: PATCH 一笔账时不许被清空的字段。数据库上就是 NOT NULL，
#: 传 null 进来原来会撞成 500
_NOT_NULLABLE = ("kind", "date", "amount_jpy", "payer_id", "title", "note")


class LedgerError(ValueError):
    def __init__(self, code: str, message: str, **detail):
        super().__init__(message)
        self.code = code
        self.detail = detail


# ------------------------------------------------------------------ 成员


def active_members(session: Session, on: dt.date | None = None) -> list[Member]:
    """某天在籍的成员，按 display_order 排。这个顺序也是分摊平局时的排序依据。"""
    on = on or today_jst()
    rows = session.exec(select(Member).order_by(Member.display_order, Member.id)).all()
    return [m for m in rows if m.is_active(on)]


# ------------------------------------------------------------------ 记一笔


#: 金额上界。超过这个数就不是手滑，是输错了。
#: 不设上界的话 10**19 会一路撞到 SQLite 的 INTEGER 上溢出成 500；
#: 而 10**18 更坏 —— 它**存得进去**，从此每张账单的合计都带着它，
#: 全局余额恒等式照样成立，屏幕上却没有一处能看出哪笔账错了。
MAX_AMOUNT = 1_000_000_000_000


#: 文本字段的上限。不设的话 10 万字的备注也照收 —— 界面被撑爆，库也白胖。
#: 前端的备注框本来就是 maxlength=40，这里给的是接口层的兜底
MAX_TITLE = 200
MAX_NOTE = 2_000
#: 业务日期的上下界。9999-12-31 原来是收的，而它会把草稿账单的覆盖期顶到 9999 年
MIN_DATE = dt.date(2000, 1, 1)
MAX_DATE_AHEAD = 366        # 最多提前一年（预付一整年的房租是真会有的事）


def _validate_amount(kind: EntryKind, amount: int) -> None:
    # bool 这一支只挡得住**服务层**的调用（测试、种子、carry）：走 HTTP 进来的话
    # Pydantic 早就把 true 转成 1 了，轮不到这里说话
    if not isinstance(amount, int) or isinstance(amount, bool):
        raise LedgerError("not_integer", f"金额必须是整数日元，收到 {amount!r}")
    if abs(amount) > MAX_AMOUNT:
        raise LedgerError(
            "amount_too_large",
            f"金额超过上限 {MAX_AMOUNT}：{amount}",
            limit=MAX_AMOUNT,
        )
    if amount == 0:
        raise LedgerError("zero_amount", "金额不能是 0")
    if kind == EntryKind.expense and amount < 0:
        raise LedgerError("bad_sign", "支出金额要填正数；退款/返现请记成「收入」")
    if kind == EntryKind.income and amount > 0:
        raise LedgerError("bad_sign", "收入金额存为负数（返现是大家一起收的钱）")
    if kind == EntryKind.settlement and amount < 0:
        raise LedgerError("bad_sign", "转账金额要填正数；方向反了就把转出/转入对调")


def _validate_text(title: str, note: str) -> None:
    if len(title) > MAX_TITLE:
        raise LedgerError("text_too_long", f"备注最多 {MAX_TITLE} 字", field="title", limit=MAX_TITLE)
    if len(note) > MAX_NOTE:
        raise LedgerError("text_too_long", f"说明最多 {MAX_NOTE} 字", field="note", limit=MAX_NOTE)


def _validate_date(on: dt.date) -> None:
    if not isinstance(on, dt.date):
        raise LedgerError("bad_date", f"日期不对：{on!r}")
    if on < MIN_DATE or on > today_jst() + dt.timedelta(days=MAX_DATE_AHEAD):
        raise LedgerError("bad_date", f"日期超出范围：{on}", min=MIN_DATE.isoformat())


def ratio_label(num: int, den: int) -> int | float:
    """两个金额差几倍，**给人看的那个数**：留两位有效数字（10.4 → 10、4.44 → 4.4、
    0.0333 → 0.033），是整数就给整数。只进提示文案，不参与任何算钱 ——
    判「够不够倍数」一律在调用方用整数乘法比，别拿这个数去比"""
    x = float(f"{num / den:.2g}")
    return int(x) if x.is_integer() else x


def split_shape(rule: dict[str, Any] | None) -> tuple[Any, ...]:
    """一条**展开过的**规则到底怎么分，拿来比「分法变没变」。

    余数归谁不算分法；权重 0 和没写是一回事；2:2:2 和 1:1:1 也是一回事
    """
    rule = rule or {}
    parts = {f: {k: v for k, v in (rule.get(f) or {}).items() if v} for f in ("weights", "adjustments", "exact")}
    unit = math.gcd(*parts["weights"].values()) or 1
    parts["weights"] = {k: v // unit for k, v in parts["weights"].items()}
    return rule.get("mode", "ratio"), parts


def _check_fixed_jump(
    session: Session,
    *,
    kind: EntryKind,
    category_id: int | None,
    amount: int,
    statement_id: int | None,
    exclude_id: int | None = None,
) -> None:
    """固定费的量级闸：这一期这一项的合计和上一期差了 fixed_jump_ratio 倍以上，就先问一句。

    固定费面板离开输入框就保存，多打一个 0（电费 87,000）或者少打一个 0
    （房租 12,000）会原样记进去，屏幕上和填对了一模一样。**不拦，只要人确认一次**：
    抛 409 amount_jump，前端问「约是上期的 10 倍，对吗」，点了确定带 confirm_jump 重发。

    比的是**分类合计**，不是单笔：上期房租分两笔记（8,700 + 300）的话，拿其中一笔比，
    下期正常的 9,000 会被当成 30 倍。两边都只数支出（收入是押金退款这种，另一回事）：
      * 这一期 ＝ 草稿（或者这笔所在的那张单子）里这一项的合计，**算上这一次写入**；
      * 上一期 ＝ 在那之前最近一张**有这一项**的账单上的合计 —— 水费隔月收，
        上一张本来就没有它。从来没出过账的项不问（没东西可比）。
    """
    limit = int(settings_svc.get(session, "fixed_jump_ratio") or 0)
    if limit <= 0 or kind != EntryKind.expense or category_id is None:
        return
    category = session.get(Category, category_id)
    if category is None or not category.monthly:
        return
    same_item = (
        Entry.category_id == category_id,
        Entry.kind == EntryKind.expense,
        Entry.deleted_at.is_(None),
    )
    here = select(func.coalesce(func.sum(Entry.amount_jpy), 0)).where(
        *same_item,
        Entry.statement_id.is_(None) if statement_id is None else Entry.statement_id == statement_id,
    )
    if exclude_id is not None:
        here = here.where(Entry.id != exclude_id)      # 改的这一笔：旧金额换成新的
    now_total = int(session.exec(here).one()) + amount
    before = (
        select(func.sum(Entry.amount_jpy))
        .join(Statement, Statement.id == Entry.statement_id)
        .where(*same_item)
        .group_by(Entry.statement_id, Statement.cut_at)
        .order_by(Statement.cut_at.desc())
        .limit(1)
    )
    if statement_id is not None:
        # 改一张旧账单上的固定费：跟**它的**上一期比，不是跟最新那张比
        own = session.get(Statement, statement_id)
        if own is not None:
            before = before.where(Statement.cut_at < own.cut_at)
    was = session.exec(before).first()
    if not was:
        return
    was = int(was)
    # 整数乘法比，不用除出来的倍数（那个只给人看）
    if now_total >= limit * was:
        direction, big, small = "up", now_total, was
    elif now_total * limit <= was:
        direction, big, small = "down", was, now_total
    else:
        return
    raise LedgerError(
        "amount_jump",
        f"固定费合计 {now_total} 和上期 {was} 差了 {limit} 倍以上，请确认",
        ratio=ratio_label(big, small),
        direction=direction,
    )


def _check_refs(
    session: Session,
    *,
    payer_id: int | None = None,
    to_member_id: int | None = None,
    member_ids: Sequence[int] | None = None,
    category_id: int | None = None,
) -> None:
    """引用到的成员/分类必须真实存在。

    不查的话，不存在的 id 会一路撞到数据库的外键约束上，返回 500 ——
    客户端拿到的是一句「服务器错误」，既看不出是哪个字段，也不知道能不能重试。
    """
    for label, mid in (("付款人", payer_id), ("转入人", to_member_id)):
        if mid is not None and session.get(Member, mid) is None:
            raise LedgerError("unknown_member", f"{label}不存在：{mid}", member_id=mid)
    for mid in member_ids or ():
        if session.get(Member, mid) is None:
            raise LedgerError("unknown_member", f"参与人不存在：{mid}", member_id=mid)
    if category_id is not None and session.get(Category, category_id) is None:
        raise LedgerError("unknown_category", f"分类不存在：{category_id}", category_id=category_id)


def _inherit(
    rule: dict[str, Any] | None,
    category_rule: dict[str, Any] | None,
    global_rule: dict[str, Any] | None,
    ids: Sequence[int],
) -> dict[str, Any]:
    """这一笔用哪条规则：送来的 → 分类默认 → 全局默认。

    后两条是**继承来的**，当初按那时候的人写：点名了这笔里没有的人（搬走了、这次没参与），
    就把他剔掉再用，别让 expand() 以 unknown_member 整笔拒收 —— 前端预览（core/seed.ts）
    本来就把这些人剔掉了，屏幕上一份好好的分摊，点保存却报错。**这次送来的规则不剔**，照旧严格校验。
    点名的人**全都**不在了的话，剔完没人分：拒收（weights_all_zero），不替人退回均分 ——
    和前端预览同一个口径（见 _prune_rule）
    """
    keep = set(ids)
    return pick_rule(rule, _prune_rule(category_rule, keep), _prune_rule(global_rule, keep))


def _away_here(session: Session, category_id: int | None, ids: Sequence[int]) -> set[int]:
    """这一笔里开着离家模式的人 —— 只在分类正是设置里那一类（away_category_id，默认伙食）时才算。

    只管**新记、而且没送分摊规则**的那种（分摊面板没动过）：人在分摊里点过了，就照他点的记；
    改旧账也不套，记下的就是记下的。前端预览是同一个口径（src/core/away.ts），所以屏幕上看到的
    「他不参与」和存进去的一样
    """
    away_cat = settings_svc.get(session, "away_category_id")
    if away_cat is None or category_id != away_cat or not ids:
        return set()
    return set(session.exec(select(Member.id).where(Member.id.in_(list(ids)), Member.away == True)))  # noqa: E712


def create_entry(
    session: Session,
    *,
    actor_id: int | None,
    kind: EntryKind,
    on: dt.date,
    amount: int,
    payer_id: int,
    rule: dict[str, Any] | None = None,
    category_rule: dict[str, Any] | None = None,
    member_ids: Sequence[int] | None = None,
    to_member_id: int | None = None,
    category_id: int | None = None,
    title: str = "",
    note: str = "",
    client_key: str | None = None,
    jump_check: bool = False,
    audit_via: dict[str, Any] | None = None,
) -> Entry:
    """记一笔，并把分摊结果**固化**成 entry_share。

    分摊只在这一刻算一次。之后改默认比例、加成员、删分类，这条账都不会变。

    `jump_check`：过一遍固定费的量级闸（_check_fixed_jump）。只有接口那一路开
    （人手填的金额）；照上期、确认已完成、种子和测试直接调这里，不问。
    `audit_via`：这一笔是从哪条路记进来的（照上期抄自哪一笔、确认的是哪张单子），
    并进审计那一条的 after_json。不进 entry_snapshot —— 那个形状和「出账后被改过」
    逐键比的那份必须一致（见 audit.py 开头）。
    """
    _check_refs(session, payer_id=payer_id, to_member_id=to_member_id,
                member_ids=member_ids, category_id=category_id)
    _validate_amount(kind, amount)
    _validate_text(title, note)
    _validate_date(on)
    if jump_check:
        _check_fixed_jump(session, kind=kind, category_id=category_id, amount=amount, statement_id=None)

    if kind == EntryKind.settlement:
        if to_member_id is None:
            raise LedgerError("missing_to_member", "转账必须指定转入人")
        if to_member_id == payer_id:
            raise LedgerError("self_transfer", "不能转给自己")
        # 转账＝付款人交钱、收款人的「应担」增加同样多。套进同一条余额公式里。
        expanded = {"mode": "exact", "exact": {mkey(to_member_id): amount}}
        ids: list[int] = [to_member_id]
    else:
        ids = list(member_ids) if member_ids is not None else [m.id for m in active_members(session, on)]
        if not ids:
            raise LedgerError("no_participants", "这一天没有在籍成员，没法分摊")
        global_rule = settings_svc.get(session, "default_rule")
        expanded = expand(_inherit(rule, category_rule, global_rule, ids), ids)
        if rule is None and kind == EntryKind.expense:
            expanded = skip_members(expanded, _away_here(session, category_id, ids))

    remainder_to = settings_svc.get(session, "remainder_to")
    if kind != EntryKind.settlement and not expanded.get("remainder_to"):
        expanded["remainder_to"] = remainder_to

    entry = Entry(
        kind=kind,
        date=on,
        title=title,
        amount_jpy=amount,
        category_id=category_id,
        payer_id=payer_id,
        to_member_id=to_member_id,
        split_rule_json=expanded,
        note=note,
        created_by=actor_id,
    )
    if expanded.get("remainder_to") == "rotate" and expanded.get("mode", "ratio") == "ratio":
        order = _canonical_order(session, participants(expanded))
        entry.rotate_seed = pick_seed(expanded, amount, order=order, so_far=rounding_drift(session))
    session.add(entry)
    session.flush()

    _write_shares(session, entry, expanded, payer_id)
    after = audit.snapshot(session, entry)
    if audit_via is not None:
        after = after | {"via": audit_via}
    audit.write(session, actor_id, "create", "entry", entry.id, None, after)
    if client_key is not None:
        # 幂等键和这笔账**同一个事务**落库：分两次 commit 的话，第二次撞上锁超时或者
        # 进程重启，账记上了键却没存下，补交时照样再记一遍
        session.add(RequestKey(key=client_key, entry_id=entry.id))
    session.commit()
    session.refresh(entry)
    return entry


def rounding_drift(session: Session) -> dict[str, Fraction]:
    """按「逐笔轮转」记的那些账，到现在每个人被零头多算 / 少算了多少円（core/rotate）。删掉的不算。"""
    rows = session.exec(
        select(Entry.id, Entry.amount_jpy, Entry.split_rule_json).where(
            Entry.deleted_at.is_(None),
            Entry.kind != EntryKind.settlement,
            func.json_extract(Entry.split_rule_json, "$.remainder_to") == "rotate",
        )
    ).all()
    shares: dict[int, dict[str, int]] = defaultdict(dict)
    for entry_id, member_id, yen in session.exec(
        select(EntryShare.entry_id, EntryShare.member_id, EntryShare.amount_jpy)
    ):
        shares[entry_id][mkey(member_id)] = yen
    return drift(
        (amount, rule, shares[eid]) for eid, amount, rule in rows if rule.get("mode", "ratio") == "ratio"
    )


def _canonical_order(session: Session, keys: Iterable[str]) -> list[str]:
    """把参与人按**成员表的固定顺序**排（display_order，再 id）。

    余数归谁是靠「成员在 order 里的下标」决胜的，所以这个顺序绝不能是
    「客户端送上来的那个字典碰巧是什么顺序」：
      * 客户端没送规则时，后端按 display_order 展开；而记一笔那屏的分摊预览
        用的是「自己排第一」的展示顺序 —— 同一笔账，预览和落库能差 1 円，
        而且换个人登录差的还是另一个人。
      * 客户端送了规则时，字典顺序就是那台手机上的展示顺序 —— 同一条规则由
        不同的人录入，分摊结果会不一样。
    排完之后，谁录的、谁在看，都不影响这笔钱怎么分。
    """
    rank = {
        mkey(m.id): (m.display_order, m.id)
        for m in session.exec(select(Member).order_by(Member.display_order, Member.id))
    }
    return sorted(keys, key=lambda k: rank.get(k) or (10**9, int(k)))


def _write_shares(session: Session, entry: Entry, expanded: dict[str, Any], payer_id: int) -> None:
    """算分摊 → 断言合计 → 落库。entry_share 只在这里被写。"""
    order = _canonical_order(session, participants(expanded))
    shares = split(
        expanded,
        entry.amount_jpy,
        order=order,
        payer=mkey(payer_id),
        rotate_seed=entry.rotation,
    )
    total = sum(shares.values())
    if total != entry.amount_jpy:  # pragma: no cover —— 引擎已保证，这是最后一道闸
        raise LedgerError("sum_mismatch", f"分摊合计 {total} ≠ 总额 {entry.amount_jpy}")
    # **逐条也要有上界。** MAX_AMOUNT 只卡 entry.amount_jpy，而真正落库的钱是
    # entry_share：ratio 模式下 base = amount − Σadjustments，一个巨大的调整额
    # 能把每个人的 share 打成天文数字，而**合计仍严格等于 amount** ——
    # 于是「Σ余额≡0」「Σshares≡amount」两条自检全绿，屏幕上却看不出哪笔账错了。
    # entry_share 只在这里写，这一处同时管住 POST / PATCH / carry / 分类规则 / 全局规则
    for key, value in shares.items():
        if abs(value) > MAX_AMOUNT:
            raise LedgerError(
                "share_too_large", f"某个人的应担超出上限：{value}",
                member=key, limit=MAX_AMOUNT,
            )

    session.exec(  # type: ignore[call-overload]
        EntryShare.__table__.delete().where(EntryShare.entry_id == entry.id)
    )
    for key, value in shares.items():
        session.add(EntryShare(entry_id=entry.id, member_id=int(key), amount_jpy=value))
    session.flush()


# ------------------------------------------------------------------ 余额


def balances(session: Session) -> dict[int, int]:
    """balance = Σ我付出的 − Σ我应担的。

    正数＝别人欠我，负数＝我欠别人。全体之和恒等于 0 —— 这是最强的自检。
    软删的账不算。
    """
    # **垫付和应担在同一条 SQL 里数完**（和 bill._opening 同一个写法）。分成两条
    # SELECT 的话它们不在同一个快照上：别人正好在两条之间记了一笔，这边数到了
    # 他垫的钱、没数到他应担的份，算出一本不平的账 —— 已出账那页的实时方案
    # （plan_simplified）会当场抛 unbalanced，GET 直接 500
    deltas = union_all(
        select(Entry.payer_id.label("mid"), Entry.amount_jpy.label("delta")).where(
            Entry.deleted_at.is_(None)
        ),
        select(EntryShare.member_id.label("mid"), (-EntryShare.amount_jpy).label("delta"))
        .join(Entry, Entry.id == EntryShare.entry_id)
        .where(Entry.deleted_at.is_(None)),
    ).subquery()
    net: dict[int, int] = {
        mid: int(total or 0)
        for mid, total in session.exec(
            select(deltas.c.mid, func.sum(deltas.c.delta)).group_by(deltas.c.mid)
        )
    }
    member_ids = [m.id for m in session.exec(select(Member).order_by(Member.display_order, Member.id))]
    return {m: net.get(m, 0) for m in member_ids}


# ------------------------------------------------------------------ 改 / 删


def update_entry(
    session: Session,
    entry: Entry,
    *,
    actor_id: int | None,
    version: int,
    fields: dict[str, Any],
    rule: dict[str, Any] | None = None,
    category_rule: dict[str, Any] | None = None,
    member_ids: Sequence[int] | None = None,
    jump_check: bool = False,
) -> Entry:
    """改一笔账。改完**当场重算这一笔**的分摊，其它账一概不动。

    version 是乐观锁：两个人同时改同一笔时，后提交的那个会被挡下来，
    而不是悄悄覆盖掉对方的修改。

    `jump_check` 同 create_entry；**金额没变的不问**（改垫付人、改分摊不是打错数）。
    """
    # PATCH 里**显式传 null** 的字段：不能留空的那几个一律当成错误挡下来。
    # 原来是直接 setattr 下去，title=None 撞 NOT NULL、kind=None 撞 _validate_amount，
    # 两条都是 500 —— 而客户端拿到「服务器错误」既看不出哪个字段，也不知道能不能重试。
    # left_on / category_id / to_member_id 不在这张表里：它们**可以**被清空
    nulled = [k for k in _NOT_NULLABLE if k in fields and fields[k] is None]
    if nulled:
        raise LedgerError(
            "null_field", f"这些字段不能清空：{', '.join(nulled)}", fields=", ".join(nulled)
        )

    if entry.deleted_at is not None:
        # 回收站里的账不许改。原来改得动而且返回 200：那边界面上已经删掉了，
        # 这边却在给它重算分摊、写审计日志，谁也不知道这笔账到底是什么状态
        raise LedgerError("entry_deleted", "这笔账已经删掉了，先撤销删除再改")

    # 乐观锁必须是**一条语句**。原来是「先读出来比一比，再写回去」：
    # 两个人同时改同一笔，两边都读到 version=1、都觉得没冲突，然后各写各的；
    # 而写 entry 和写 entry_share 又是分开两步，交错之后能留下
    # 「金额是后写那个人的、分摊还是先写那个人的」这种 Σshares ≠ amount 的账 ——
    # 那是全局余额恒等式的地基。下面这条 UPDATE ... WHERE version = ? 由数据库
    # 保证只有一个人抢得到
    claimed = session.execute(
        sa_update(Entry).where(Entry.id == entry.id, Entry.version == version).values(version=version + 1)
    )
    if claimed.rowcount == 0:
        session.rollback()
        session.refresh(entry)
        raise LedgerError(
            "version_conflict",
            "这笔账刚被人改过，请刷新后重试",
            expected=entry.version,
            got=version,
        )
    entry.version = version + 1     # ORM 手里那份跟上，后面 add() 才不会写回旧值
    before = audit.snapshot(session, entry)
    prev_kind = entry.kind          # 下面几行就要被覆盖掉，先留一份
    prev_category_id = entry.category_id

    amount = fields.get("amount_jpy", entry.amount_jpy)
    kind = fields.get("kind", entry.kind)
    on = fields.get("date", entry.date)
    payer_id = fields.get("payer_id", entry.payer_id)
    to_member_id = fields.get("to_member_id", entry.to_member_id)
    # **先验再改。** 原来先把 category_id 写到 entry 上再验：验的时候
    # session.get() 触发 autoflush，把一个不存在的分类 id 先 UPDATE 进库 —— 撞外键，
    # 裸 500。同一个输入走 POST 是规规矩矩的 400 unknown_category
    _check_refs(session, payer_id=payer_id, to_member_id=to_member_id,
                member_ids=member_ids, category_id=fields.get("category_id"))
    _validate_amount(kind, amount)
    _validate_text(fields.get("title", entry.title), fields.get("note", entry.note))
    _validate_date(on)
    if jump_check and amount != entry.amount_jpy:
        _check_fixed_jump(
            session, kind=kind, category_id=fields.get("category_id", entry.category_id),
            amount=amount, statement_id=entry.statement_id, exclude_id=entry.id,
        )

    for key in ("title", "note", "category_id"):
        if key in fields:
            setattr(entry, key, fields[key])

    entry.kind, entry.date, entry.amount_jpy = kind, on, amount
    entry.payer_id, entry.to_member_id = payer_id, to_member_id

    if kind == EntryKind.settlement:
        if to_member_id is None:
            raise LedgerError("missing_to_member", "转账必须指定转入人")
        if to_member_id == payer_id:
            raise LedgerError("self_transfer", "不能转给自己")
        expanded = {"mode": "exact", "exact": {mkey(to_member_id): amount}}
    else:
        # **从转账改成支出/收入时，旧规则一点都不能继承。**
        # 转账的规则是 {"mode":"exact","exact":{转入人: 全额}}，拿它当分摊基准
        # 会把整笔钱算到当初那个转入人头上 —— 悄无声息，谁也看不出来。
        inheritable = prev_kind != EntryKind.settlement

        if member_ids is not None:
            ids = list(member_ids)
        else:
            # 参与人按「谁最有发言权」取：
            #   1. 这次提交的规则自己点名的人 —— 用户刚在分摊面板上选好的。
            #      不认它的话，新室友搬进来之后改任何一笔旧账都会被 expand()
            #      以 unknown_member 挡死，那笔账从此再也改不动
            #   2. 这笔账原来的参与人（**不按新日期重挑**：改日期不该换人）
            #   3. 实在没有，才按这笔账的日期取在籍成员
            from_rule = named_members(rule) if rule is not None else []
            from_entry = [int(k) for k in participants(entry.split_rule_json)] if inheritable else []
            ids = from_rule or from_entry or [m.id for m in active_members(session, on)]
            # 参与人从规则里推出来时，得自己再验一遍存在性 —— 上面那次 _check_refs
            # 验的是 body 里显式传的 member_ids。规则里点名一个不存在的 id 的话，
            # expand() 会觉得「规则和参与人对得上」放行，一直到写 entry_share 才撞外键：
            # 同一个输入走 POST 是规规矩矩的 400，走 PATCH 却是 500
            _check_refs(session, member_ids=ids)

        # 换了分类就该用新分类的默认分摊 —— 界面上分摊预览当场就变成新分类的样子了，
        # 继续沿用旧规则的话，存下去和刚才看到的不是一回事
        category_changed = entry.category_id != prev_category_id
        global_rule = settings_svc.get(session, "default_rule")
        keep_old = member_ids is None and inheritable and not category_changed
        base = rule if rule is not None else (entry.split_rule_json if keep_old else None)
        expanded = expand(_inherit(base, category_rule, global_rule, ids), ids)
        if not expanded.get("remainder_to"):
            expanded["remainder_to"] = settings_svc.get(session, "remainder_to")

    entry.split_rule_json = expanded
    entry.updated_at = now_utc()   # version 在最上面那条 UPDATE 里已经加过了
    session.add(entry)
    session.flush()

    _write_shares(session, entry, expanded, payer_id)
    after = audit.snapshot(session, entry)
    same = ("updated_at", "version")
    if {k: v for k, v in after.items() if k not in same} == {k: v for k, v in before.items() if k not in same}:
        # 原样点了一次「保存」：什么都没变，就当没来过 —— 不推 version（别让另一台正开着
        # 编辑页的手机平白撞冲突），也不记审计（已出的账单会因此挂上「出账后被改过」）
        session.rollback()
        session.refresh(entry)
        return entry
    audit.write(session, actor_id, "update", "entry", entry.id, before, after)
    session.commit()
    session.refresh(entry)
    return entry


def delete_entry(
    session: Session, entry: Entry, *, actor_id: int | None, version: int | None = None
) -> None:
    """软删，进回收站。分摊快照留着 —— 但余额不再算它。

    带 version 就先核乐观锁：打开编辑页之后这笔被人改过、或者被出账带走了，
    删的就不是屏幕上那一笔了。已经删掉的再删一次什么都不做（重试不该再记一条审计）
    """
    if entry.deleted_at is not None:
        return
    before = audit.snapshot(session, entry)
    # **认领和删除是一条 UPDATE**（和 update_entry 同一个写法）：先读 version 再写的话，
    # 中间正好有人出账或者改了这笔，核过的 version 就不作数了 —— 刚发出去的账单
    # 上的一笔被删掉，也没有 409
    cond = [Entry.id == entry.id, Entry.deleted_at.is_(None)]
    if version is not None:
        cond.append(Entry.version == version)
    claimed = session.execute(
        sa_update(Entry).where(*cond).values(deleted_at=now_utc(), version=Entry.version + 1)
    )
    if claimed.rowcount == 0:
        session.rollback()
        session.refresh(entry)
        if entry.deleted_at is not None:
            return                                   # 别人刚删过：重复删什么都不做
        raise LedgerError(
            "version_conflict", "这笔账刚被人改过，请刷新后重试", expected=entry.version, got=version
        )
    # version 也推进了：别人手里那份就此过期。不推的话，另一台手机拿着删除前的
    # version 去改，乐观锁还以为没人动过
    session.refresh(entry)
    audit.write(session, actor_id, "delete", "entry", entry.id, before, None)
    session.commit()


def restore_entry(session: Session, entry: Entry, *, actor_id: int | None) -> None:
    """从回收站捞回来。"""
    # 本来就没删（撤销提示被连点两下）：什么都不做。照做的话 version 白涨一次、
    # 审计里多一条 restore —— 它若是出过账的那笔，那张账单就平白挂上「出账后被改过 1 处」
    if entry.deleted_at is None:
        return
    entry.deleted_at = None
    entry.version += 1
    session.add(entry)
    audit.write(session, actor_id, "restore", "entry", entry.id, None, audit.snapshot(session, entry))
    session.commit()
