"""账单 —— 按「点出账单的那一刻」切，不按日历切。

    还没出账的账目（statement_id IS NULL）合起来就是**当前这张草稿账单**。
    点「出账单」＝ 把它们一次性归到一张 Statement 上、冻结快照，
    之后再记的账自动进下一张。

这么做去掉了一整套按日历归期的机制：起算日、月份边界、「这笔落进了哪一期」、
改起算日导致账期重叠、关账/解锁。那些问题全是日历边界自己造出来的。

**不锁定历史**。余额是全局累计的，事后改一笔已出账的账，差额会原样出现在
下一张的「上期结转」里，钱不会算错。所以不需要「关账」这道门 ——
只需要把「这一期在出账后被改过」这件事**显示出来**，让结转解释得清。

账单展示 = 上期结转 + 本期发生 + 本期已收付：

    closing = opening + (垫付 − 代收 − 应担) + (转出 − 转入)
"""

from __future__ import annotations

import datetime as dt
import logging
import threading
from typing import Any

from sqlalchemy import case, func, or_, union_all
from sqlalchemy import update as sa_update
from sqlmodel import Session, select

from app.core.settle import SettleError, Transfer, plan_pairwise, plan_simplified
from app.models import (
    AuditLog,
    Category,
    Entry,
    EntryKind,
    EntryShare,
    Member,
    Statement,
    now_utc,
    jst_date,
    today_jst,
)
from app.services import audit, ledger, review
from app.services import settings as settings_svc

log = logging.getLogger("nagaya")


class BillError(ValueError):
    def __init__(self, code: str, message: str, **detail):
        super().__init__(message)
        self.code = code
        self.detail = detail


# ------------------------------------------------------------------ 取数


def unbilled(session: Session) -> list[Entry]:
    """还没出账的账目 —— 它们合起来就是当前这张草稿账单。"""
    return list(
        session.exec(
            select(Entry)
            .where(Entry.statement_id.is_(None), Entry.deleted_at.is_(None))
            .order_by(Entry.date, Entry.id)
        )
    )


def entries_of(session: Session, statement_id: int) -> list[Entry]:
    return list(
        session.exec(
            select(Entry)
            .where(Entry.statement_id == statement_id, Entry.deleted_at.is_(None))
            .order_by(Entry.date, Entry.id)
        )
    )


def _shares_of(session: Session, entry_ids: list[int]) -> dict[int, dict[int, int]]:
    if not entry_ids:
        return {}
    # 只取三列，不把每一行分摊都造成 ORM 对象：一张账单几百笔 × 三个人，
    # 光是造对象就占了取数的一大半
    out: dict[int, dict[int, int]] = {}
    for eid, mid, amount in session.exec(
        select(EntryShare.entry_id, EntryShare.member_id, EntryShare.amount_jpy).where(
            EntryShare.entry_id.in_(entry_ids)
        )
    ):
        out.setdefault(eid, {})[mid] = amount
    return out


def latest_statement_id(session: Session, exclude: int | None = None) -> int:
    """最近一张出过的账单的 id，没出过账就是 0。

    「照上期」和「出账」拿它核「手机上看到的还是不是最新那张」（after_statement_id）：
    两台手机同时出账、都勾着「先按上期记上」，后到的那台会把房租记进**下一期**，
    再出一张只有房租的账单 —— 房租就收了两遍。
    """
    stmt = select(Statement.id)
    if exclude is not None:
        stmt = stmt.where(Statement.id != exclude)
    return session.exec(stmt.order_by(Statement.cut_at.desc()).limit(1)).first() or 0


def _earlier_ids(session: Session, statement: Statement | None) -> list[int] | None:
    """这张账单**之前**出过的那些单子。None ＝ 不限（草稿：全部出过账的都算）。"""
    if statement is None:
        return None
    # 只要 id。整行取的话每张单子的快照 JSON 都要解析一遍，而这里一个字都用不上
    return list(session.exec(select(Statement.id).where(Statement.cut_at < statement.cut_at)))


def _scope_billed(stmt, ids: list[int] | None):
    """把查询限定在「这张账单之前出过账的那些账目」上。"""
    stmt = stmt.where(Entry.deleted_at.is_(None), Entry.statement_id.is_not(None))
    return stmt if ids is None else stmt.where(Entry.statement_id.in_(ids))


def _opening(session: Session, statement: Statement | None) -> dict[int, int]:
    """上期结转 ＝ 这张账单之前的全部账目让每个人净赚/净欠多少。

    **用 SQL 聚合，不把账本搬进内存。** 原来的写法是先把之前所有 Entry 全部 ORM 化，
    再把它们的 EntryShare 全部捞出来在 Python 里一条条加。
    账单页是这个 App 最常开的一屏，而这个成本**随历史线性增长，永远只会更慢** ——
    实测 5 年 3000 笔时 build_bill 要 120ms，其中 110ms 花在这里，
    而 ledger.balances() 干同样的活只要 3.4ms，差的就是这两条 group by。
    """
    ids = _earlier_ids(session, statement)
    if ids is not None and not ids:
        return {}
    # **垫付和应担必须在同一条 SQL 里数完。**（账单的读接口现在整个请求看同一刻的账本，
    # 见 db.get_snapshot；出账这类写接口的前半段没有，这里仍然不能拆。）
    # 分成两条 SELECT 的话它们不在同一个快照上 —— pysqlite 不会为 SELECT 开事务，
    # 每条自己取一次最新状态。于是别人在这两条之间记了一笔（手机上按下保存，
    # 电脑上正好在看账单），这边就会「数到了他垫的钱、没数到他应担的份」，
    # 算出一本不平的账 → settle.plan 抛 unbalanced → GET /api/bill 直接 500。
    # 账是好的，只是被看的那一瞬间是斜的。一条 UNION ALL + 一次 group by 就没这个缝
    deltas = union_all(
        _scope_billed(
            select(Entry.payer_id.label("mid"), Entry.amount_jpy.label("delta")), ids
        ),
        _scope_billed(
            select(
                EntryShare.member_id.label("mid"),
                (-EntryShare.amount_jpy).label("delta"),
            ).join(Entry, Entry.id == EntryShare.entry_id),
            ids,
        ),
    ).subquery()
    return {
        mid: int(total or 0)
        for mid, total in session.exec(
            select(deltas.c.mid, func.sum(deltas.c.delta)).group_by(deltas.c.mid)
        )
    }


def _opening_and_live(
    session: Session, statement: Statement, member_ids: list[int]
) -> tuple[dict[int, int], dict[int, int]]:
    """一张出过的账单要的两份余额，**一条 SQL 数完**：
    上期结转（这张之前出过账的那些）和此刻的实时余额（全部没删的账）。

    原来是 _opening 一遍、ledger.balances 又一遍，两次都把整本账扫一遍；
    而且两条 SELECT 不在同一个快照上（理由见 _opening 里那段）。
    """
    ids = _earlier_ids(session, statement)
    if not ids:
        # 头一张：没有上期结转。这时合并反而更慢（多一个用不上的条件列）
        live = ledger.balances(session)
        return {}, {m: live.get(m, 0) for m in member_ids}
    deltas = union_all(
        select(Entry.statement_id.label("st"), Entry.payer_id.label("mid"), Entry.amount_jpy.label("delta"))
        .where(Entry.deleted_at.is_(None)),
        select(
            Entry.statement_id.label("st"),
            EntryShare.member_id.label("mid"),
            (-EntryShare.amount_jpy).label("delta"),
        )
        .join(Entry, Entry.id == EntryShare.entry_id)
        .where(Entry.deleted_at.is_(None)),
    ).subquery()
    opening: dict[int, int] = {}
    live: dict[int, int] = {}
    for mid, before, now in session.exec(
        select(
            deltas.c.mid,
            # 草稿里的账 statement_id 是 NULL，NULL IN (...) 不成立 —— 正好不算进结转
            func.sum(case((deltas.c.st.in_(ids), deltas.c.delta), else_=0)),
            func.sum(deltas.c.delta),
        ).group_by(deltas.c.mid)
    ):
        if before:
            opening[mid] = int(before)
        live[mid] = int(now or 0)
    return opening, {m: live.get(m, 0) for m in member_ids}


def _covers_from(prev: Statement | None, dates: list[dt.date]) -> str | None:
    """这张单子的覆盖期从哪天算起。

    正常就是**上一次出账那天** —— 它管的是那之后的一切。头一张没有上一次，
    从第一笔算起。

    但补录/回收站恢复出来的账，日期可能比上次出账还早（记一笔的日期下限只挡新记的，
    改已有的那笔不受限）。真出现了就取更早的那个 —— 否则「7/28 〜 7/2」这种
    头尾颠倒的区间会直接摆在账单顶上。
    """
    if not dates:
        return None
    first = min(dates)
    if prev is None:
        return first.isoformat()
    return min(jst_date(prev.cut_at), first).isoformat()


# ------------------------------------------------------------------ 账单


def help_buy_for(
    kind: EntryKind, payer_id: int, shares: dict[int, int], *, fixed_cost: bool = False
) -> int | None:
    """这笔是不是「帮买」：一笔支出，付款人自己一分不担、全算在**一个**别人头上。是就返回那个人。

    帮买不是单独一种账（记一笔那屏是转账页里的一个开关），存下去就是一笔普通支出 ——
    余额、转账方案、「已结清」全照支出算，只有显示时要认出来。
    **固定费不算**（fixed_cost：这笔挂在固定费分类上）：「Kan 的车位」从 Go 的卡上扣，形状一模一样，
    可它在账单的固定费那块已经列着 —— 再认成帮买，就是同一笔钱说两遍：账单头注「含帮买」、
    复制出去的文字里多一行没有名目的「Go 替 Kan 买」。
    **前端 src/core/helpBuy.ts 是同一条规则**，改一边要改另一边（各有单测钉着）。
    """
    if kind != EntryKind.expense or fixed_cost:
        return None
    bearers = [m for m, v in shares.items() if v]
    return bearers[0] if len(bearers) == 1 and bearers[0] != payer_id else None


def _spending(
    entries: list[Entry], shares: dict[int, dict[int, int]], fixed: set[int]
) -> dict[str, tuple[int | None, int, int]]:
    """「其他开销」按分类合起来：{key: (分类 id, 合计, 笔数)}。不含固定费分类和转账。

    帮买、收入各自单独成类，不管挂着哪个分类 —— 混进「伙食」里的话，那一类花了多少就看不出来了。
    收入给正数。
    """
    out: dict[str, tuple[int | None, int, int]] = {}
    for e in entries:
        if e.kind == EntryKind.settlement or e.category_id in fixed:
            continue
        cid = None
        if e.kind == EntryKind.income:
            key = "income"
        elif help_buy_for(e.kind, e.payer_id, shares.get(e.id, {})) is not None:
            key = "help"
        else:
            cid = e.category_id
            key = "none" if cid is None else f"c{cid}"
        _, total, count = out.get(key, (None, 0, 0))
        out[key] = (cid, total + abs(e.amount_jpy), count + 1)
    return out


def _spending_rows(
    session: Session, entries: list[Entry], shares: dict[int, dict[int, int]], fixed: set[int],
    prev: Statement | None,
) -> list[dict[str, Any]]:
    """上面那份，每类带上「上一张同一类多少」。金额大的在前，收入排最后。"""
    now = _spending(entries, shares, fixed)
    before = None
    if prev is not None and now:
        old = entries_of(session, prev.id)
        before = _spending(old, _shares_of(session, [e.id for e in old]), fixed)
    return [
        {"key": key, "category_id": cid, "total": total, "count": count,
         "prev_total": None if before is None else before.get(key, (None, 0, 0))[1]}
        for key, (cid, total, count) in sorted(now.items(), key=lambda kv: (kv[0] == "income", -kv[1][1], kv[0]))
    ]


def _fixed_ids(session: Session) -> set[int]:
    """固定费分类（含归档的）"""
    return set(session.exec(select(Category.id).where(Category.monthly == True)))  # noqa: E712


def _all_members(session: Session) -> list[Member]:
    return list(session.exec(select(Member).order_by(Member.display_order, Member.id)))


def review_keys(session: Session, viewer_id: int) -> set[str]:
    """这个人此刻在草稿上能看到的「待核对」各条的 key（点过「没问题」的也算）。"""
    entries = unbilled(session)
    shares = _shares_of(session, [e.id for e in entries])
    fixed = _fixed_ids(session)
    helped = {
        e.id: who for e in entries
        if (who := help_buy_for(e.kind, e.payer_id, shares.get(e.id, {}), fixed_cost=e.category_id in fixed))
        is not None
    }
    return review.keys_of(
        review.draft_review(session, entries, shares, _all_members(session), fixed, helped, viewer_id)
    )


def build_bill(
    session: Session, statement: Statement | None = None, *, viewer_id: int | None = None
) -> dict[str, Any]:
    """statement 传 None ＝ 当前这张还没出的草稿账单。viewer_id：谁在看（review.share_edits 只给当事人）。"""
    # **草稿的「最近一张」要在读账目之前拿。** 调用方没开快照（db.get_snapshot）时，每条 SELECT 各看各的：
    # 放到最后再读的话，别的手机正好在这中间出完账，拿到的就是「旧草稿 + 新 id」——
    # 弹框照样勾着「先按上期记上：房租」，带着新 id 一路过关，房租进了下一期，
    # 再出一张只有房租的单子。先拿就只会是「旧 id + 新草稿」，最坏 409 bill_changed
    head = latest_statement_id(session) if statement is None else None
    entries = unbilled(session) if statement is None else entries_of(session, statement.id)
    shares = _shares_of(session, [e.id for e in entries])
    members = _all_members(session)
    if statement is None:
        opening = _opening(session, None)
        live_balances: dict[int, int] | None = None
    else:
        opening, live_balances = _opening_and_live(session, statement, [m.id for m in members])

    owed: dict[int, int] = {}
    paid: dict[int, int] = {}           # 只算支出
    collected: dict[int, int] = {}      # 他代收的收入，正数。混进 paid 里就成了「已垫付 -¥16,891」
    out_: dict[int, int] = {}
    in_: dict[int, int] = {}
    total_expense = total_income = 0
    #: 帮买那几笔。合计照算（口径不变），账单上注一句「含帮买 ¥X」，复制出去的文字里单列
    help_items: list[dict[str, Any]] = []
    #: 挂在这上面的不认作帮买，理由见 help_buy_for
    fixed = _fixed_ids(session)

    for e in entries:
        if e.kind == EntryKind.settlement:
            out_[e.payer_id] = out_.get(e.payer_id, 0) + e.amount_jpy
            if e.to_member_id is not None:
                in_[e.to_member_id] = in_.get(e.to_member_id, 0) + e.amount_jpy
            continue
        for m, sh in shares.get(e.id, {}).items():
            owed[m] = owed.get(m, 0) + sh
        if e.kind == EntryKind.expense:
            paid[e.payer_id] = paid.get(e.payer_id, 0) + e.amount_jpy
            total_expense += e.amount_jpy
            helped = help_buy_for(e.kind, e.payer_id, shares.get(e.id, {}), fixed_cost=e.category_id in fixed)
            if helped is not None:
                help_items.append(
                    {"entry_id": e.id, "payer_id": e.payer_id, "for_id": helped,
                     "amount": e.amount_jpy, "title": e.title}
                )
        else:
            collected[e.payer_id] = collected.get(e.payer_id, 0) - e.amount_jpy
            total_income += e.amount_jpy

    rows = []
    closing: dict[int, int] = {}
    for m in members:
        o = opening.get(m.id, 0)
        c = (
            o + (paid.get(m.id, 0) - collected.get(m.id, 0) - owed.get(m.id, 0))
            + (out_.get(m.id, 0) - in_.get(m.id, 0))
        )
        closing[m.id] = c
        # 搬走的人：**还有账就留着，全零就不占位**。
        # 欠着钱走的必须一直挂在账单上直到结清（这也是「退出不删人」的意义）；
        # 但结清了还天天占一行 0，往后每张账单都得带着前室友的名字
        moved_out_and_clear = not m.is_active() and not (
            o or c or owed.get(m.id) or paid.get(m.id) or collected.get(m.id) or out_.get(m.id) or in_.get(m.id)
        )
        if moved_out_and_clear:
            continue
        rows.append(
            {
                "member_id": m.id,
                "opening": o,
                "owed": owed.get(m.id, 0),
                "paid": paid.get(m.id, 0),
                "collected": collected.get(m.id, 0),
                "transferred_out": out_.get(m.id, 0),
                "transferred_in": in_.get(m.id, 0),
                "closing": c,
            }
        )

    # 已出账的单子用**当初冻结的那份**转账方案 —— 那才是真发到群里、大家照着转的钱。
    # 事后改了这张单子上的账，差额走下一张的「上期结转」，历史方案不该跟着变：
    # 方案一变，「已收到」的勾（按方案下标对位）就会对到别的行上去。
    simplify = bool(settings_svc.get(session, "simplify_debts"))
    frozen_plan = (statement.snapshot_json or {}).get("transfers") if statement else None
    if frozen_plan is not None:
        transfers: list[Transfer] = [Transfer(**t) for t in frozen_plan]
    else:
        transfers = _plan(session, closing, statement, simplify)

    # 「**此刻**该谁给谁多少」—— 和「未出账」那页看到的是同一份。
    #
    # 已出账那张单子上的每人行和转账方案说的都是**出账那一刻**的事（方案还是冻结的），
    # 这是对的：账单是一份历史陈述。但界面上最显眼的那句大字和「确认已完成」按钮
    # 是**行动指示**，它们必须按现在的实际情况说话。不这么分开的话：
    #   * 钱已经还清的人，屏幕照样命令他「你要给 Zen ¥9,999」—— 他真会再转一次；
    #   * 出账之后大家换了条路结清（现金、并单转、经第三人），冻结方案里那一对
    #     再也不会走钱，而按钮还亮着 —— 按一下就是凭空造一笔债。
    # 更早那些单子已经靠「收掉按钮」堵住了，最新那张漏了，而最新那张恰恰是
    # 出完账默认停的那一页。
    #
    # 草稿那页的每人行和方案本来就是实时的（它覆盖全部账目），别再算一遍。
    if statement is None:
        live_closing, live_transfers = closing, transfers
    else:
        live_closing = live_balances or {}
        live_transfers = _plan(session, live_closing, None, simplify)

    dates = [e.date for e in entries]
    ref = statement.cut_at if statement else now_utc()
    # LIMIT 1：原来不带，把之前的每一张单子连快照 JSON 一起全取出来，只用第一张
    prev = session.exec(
        select(Statement).where(Statement.cut_at < ref).order_by(Statement.cut_at.desc()).limit(1)
    ).first()
    # 刚出过账又出一张，多半是临时结的小账，固定费还没到下一轮 —— 默认别带上。
    # 阈值在设置里，代码只认这个数怎么用。
    # 「上一轮」按**结过固定费的那一张**算：月中结过一次日常小账（不含固定费）的话，
    # 拿它来量，月底那次正经出账就会因为「才过了几天」默认不含固定费。
    # 上一张本身就结了固定费（绝大多数时候）就是它，不用再查一遍
    if prev is None or (prev.snapshot_json or {}).get("include_monthly", True) is not False:
        prev_monthly = prev
    else:
        prev_monthly = last_monthly_cut(session, before=ref)
    # 按 JST 的**自然日**数，不是 24 小时整段。昨晚 23 点出的账、今天上午再出一张，
    # 整段算只有 0.5 天 → 0 天，会让「包括固定费」在该勾的时候默认不勾
    gap_days = (jst_date(ref) - jst_date(prev_monthly.cut_at)).days if prev_monthly else None
    threshold = int(settings_svc.get(session, "monthly_gap_days"))
    return {
        "prev_cut_at": prev.cut_at.isoformat() if prev else None,
        "prev_label": prev.label if prev else None,
        # 草稿：最近一张的 id（没出过账是 0）。出账、「先按上期记上」都带着它回来，
        # 服务器那边已经不是这张了就 409 bill_changed（见 latest_statement_id）
        "prev_statement_id": head if statement is None else (prev.id if prev else 0),
        "days_since_prev_cut": gap_days,
        "suggest_monthly": gap_days is None or gap_days >= threshold,
        "statement_id": statement.id if statement else None,
        "label": statement.label if statement else None,
        "is_draft": statement is None,
        "cut_at": statement.cut_at.isoformat() if statement else None,
        # 起始日 ＝ **上一次出账那天**，不是这张单子里最早那笔的日期。
        # 「7 月那张从 7/2 开始」是错觉 —— 7/1 没人花钱而已，它管的是
        # 6/30 出账之后的一切。头一张没有上一次，只能从第一笔算起。
        # 一笔都没有就是**什么都没覆盖**，两端一起留空。
        # 只给 from 不给 to 的话，界面上会显示成「2026-09-22 〜 」这样断一截
        "covers_from": _covers_from(prev, dates),
        "covers_to": max(dates).isoformat() if dates else None,
        "total_expense": total_expense,
        "total_income": total_income,
        "help_total": sum(h["amount"] for h in help_items),
        "help_items": help_items,
        "spending": _spending_rows(session, entries, shares, fixed, prev),
        "entry_count": len(entries),
        "members": rows,
        "transfers": [t._asdict() for t in transfers],
        # 行和方案是**历史**，下面这两个是**此刻** —— 大字、进度、按钮都归它们管
        "live_closing": live_closing,
        "live_transfers": [t._asdict() for t in live_transfers],
        "simplified": simplify,
        # 出账之后又被改过的话要说出来，否则下一张的「上期结转」没人解释得清
        "edited_after_cut": _edited_after_cut(session, statement, rows, total_expense),
        # 已出的账单上「本期固定费」列哪几项（没记钱的按 ¥0 列）。草稿那页有自己的面板
        "monthly_ids": billed_monthly_ids(session, statement) if statement is not None else None,
        # 草稿上要人看一眼的几样（见 review.py），只标不改，点过「没问题」的不列。
        # 已出的账单不给：D30 改过固定费的日期、冻结的历史，挂上去就是永久的噪音
        "review": (
            review.drop_acked(session, review.draft_review(
                session, entries, shares, members, fixed,
                {h["entry_id"]: h["for_id"] for h in help_items}, viewer_id,
            ))
            if statement is None
            else None
        ),
        # 草稿的「上期结转」和最近那张出账时冻结的结余对不上 —— 那张（或更早的）出账后被改过
        "opening_drift": _opening_drift(prev, opening) if statement is None else None,
        # 这张单子上的转账记完了没有 —— 「转账按钮都点过了就显示结清」
        **settlement_progress(session, statement),
    }


def _plan(
    session: Session, balances: dict[int, int], statement: Statement | None, simplify: bool
) -> list[Transfer]:
    """转账方案。**两种模式都先核 Σ结余 == 0**。

    原来只有「最少转账」会核（plan_simplified 自己抛 unbalanced）：一笔分摊合计对不上
    金额的坏账，最少转账模式下整个账单页 500，「按原始债权」模式下却照常 200 ——
    每人结余加起来不是 0、转账方案也加不平，账本悄悄错着，什么都不报。
    两种模式坏了都该是同一个样子（SettleError 故意是 500，理由见 core/settle.py）。

    抛出去之前把**哪几笔**分摊合计 ≠ 金额写进日志：500 页面上只有一个总数，
    人得知道去改哪一笔。一笔都没有的话，多半是读的那一瞬间账本是斜的（并发写；
    读接口有 db.get_snapshot 挡着，只剩写接口可能），不是账坏了 —— 日志里也照实说。只记日志，不修。
    """
    try:
        total = sum(balances.values())
        if total != 0:
            raise SettleError("unbalanced", f"余额合计是 {total}，不是 0，账本已经不平了", total=total)
        return plan_simplified(balances) if simplify else plan_pairwise(_pair_debts(session, statement))
    except SettleError:
        log.error("账本不平：分摊合计 ≠ 金额的账目 %s（空 ＝ 账目本身是好的，多半是并发写时读斜了）",
                  _unbalanced_entries(session))
        raise


def _unbalanced_entries(session: Session) -> list[int]:
    """分摊合计 ≠ 金额的那几笔（没删的）。一条 SQL：逐笔把 entry_share 加起来跟 amount_jpy 比"""
    sums = (
        select(EntryShare.entry_id, func.sum(EntryShare.amount_jpy).label("total"))
        .group_by(EntryShare.entry_id)
        .subquery()
    )
    return list(
        session.exec(
            select(Entry.id)
            .outerjoin(sums, sums.c.entry_id == Entry.id)
            .where(Entry.deleted_at.is_(None), func.coalesce(sums.c.total, 0) != Entry.amount_jpy)
            .order_by(Entry.id)
        )
    )


def _opening_drift(prev: Statement | None, opening: dict[int, int]) -> dict[str, Any] | None:
    """草稿的「上期结转」还是不是最近那张出账时冻结的那组结余。

    已出的账单事后被改，钱不会算错（差额进草稿的上期结转），但草稿页上的数字
    跟着变了却什么都不说 —— 而那是打开 App 默认停的一页。最近那张自己会挂
    「出账后被改过」（被改的是它，或者更早那张），这里只负责指过去。
    按数值比、成员取并集缺的按 0：原样保存、改了又改回都不会报；
    老快照没有每人行时比不了，不瞎报。
    """
    if prev is None:
        return None
    frozen = {r["member_id"]: r["closing"] for r in (prev.snapshot_json or {}).get("members", [])}
    if not frozen:
        return None
    if any(opening.get(m, 0) != frozen.get(m, 0) for m in frozen.keys() | opening.keys()):
        return {"statement_id": prev.id, "label": prev.label}
    return None


def billed_monthly_ids(session: Session, statement: Statement) -> list[int]:
    """一张出过的账单上，「本期固定费」列哪几项 —— **没记钱的也列，按 ¥0**。

    只列有钱的那几项的话，出账前面板上是五行、出账后只剩一行：两页同一块
    高低不一，而且「燃气那期没填」和「燃气那期不存在」看上去一模一样。
    清单在出账那一刻记进快照（cut_statement）；这个标记之前出的老账单按现在的
    固定费清单列。没结固定费的那种小账（include_monthly=False）一项都不列。
    """
    snap = statement.snapshot_json or {}
    if "monthly_ids" in snap:
        return list(snap["monthly_ids"])
    if snap.get("include_monthly", True) is False:
        return []
    rows = session.exec(
        select(Category)
        .where(Category.monthly == True, Category.archived == False)  # noqa: E712
        .order_by(Category.display_order, Category.id)
    )
    return [c.id for c in rows]


#: 「这一张结了固定费」：出账时记进快照的 include_monthly 不是 false（老账单没有这个键，当完整出账）
_INCLUDED_MONTHLY = func.coalesce(func.json_extract(Statement.snapshot_json, "$.include_monthly"), 1) != 0


def last_monthly_cut(session: Session, before: dt.datetime | None = None) -> Statement | None:
    """最近一张**结了固定费**的账单 —— 出账时没选「不含固定费」的那种。

    「不含固定费」的小账不是一期的边界：固定费那一轮该从哪天算、本期删掉的
    固定费算不算「本期删的」，都得从结了固定费的那一张量起。
    判据是出账时记进快照的 include_monthly；这个标记之前出的老账单一律当完整出账。
    账单一年十来张，逐张看快照比写 JSON 查询省事也好读。
    """
    # 在 SQL 里挑，LIMIT 1。原来是把每一张连快照整个取出来在 Python 里一张张看
    stmt = select(Statement).where(_INCLUDED_MONTHLY)
    if before is not None:
        stmt = stmt.where(Statement.cut_at < before)
    return session.exec(stmt.order_by(Statement.cut_at.desc()).limit(1)).first()


def monthly_cut_ids(session: Session) -> list[int]:
    """结了固定费的那些账单，从旧到新。和 last_monthly_cut 同一个判据。

    固定费的「一期」按它们数：中途出的不含固定费的小账不算一期，
    数进去的话隔月收的水费会被当成「隔了三期」。
    """
    return list(session.exec(select(Statement.id).where(_INCLUDED_MONTHLY).order_by(Statement.cut_at)))


def _pair_debts(session: Session, statement: Statement | None) -> dict[tuple[int, int], int]:
    """逐对债权，用于「按原始债权结算」：谁垫的钱就还给谁。

    覆盖范围 ＝ 这张账单**自己的**账目 ＋ 它之前出过账的全部账目（草稿就是全部）。
    和 _opening 一样走 SQL 聚合：原来这里把同一批 share 又整个捞了第二遍
    （_opening 一遍、这里一遍），5 年数据下光这一处就是 78ms。
    """
    ids = _earlier_ids(session, statement)

    def scope(stmt):
        stmt = stmt.where(Entry.deleted_at.is_(None))
        if statement is None:
            return stmt                                  # 草稿：出过账的 + 没出账的，全算
        if ids:
            return stmt.where(
                or_(Entry.statement_id == statement.id, Entry.statement_id.in_(ids))
            )
        return stmt.where(Entry.statement_id == statement.id)

    debts: dict[tuple[int, int], int] = {}
    rows = session.exec(
        scope(
            select(EntryShare.member_id, Entry.payer_id, func.sum(EntryShare.amount_jpy))
            .join(Entry, Entry.id == EntryShare.entry_id)
            .where(Entry.kind != EntryKind.settlement)
        ).group_by(EntryShare.member_id, Entry.payer_id)
    )
    for member_id, payer_id, total in rows:
        if member_id == payer_id or not total:
            continue
        key = (member_id, payer_id)
        debts[key] = debts.get(key, 0) + int(total)

    # 转账反向抵消：A 转给 B，就是 B 对 A 的债权少了这么多
    paid = session.exec(
        scope(
            select(Entry.to_member_id, Entry.payer_id, func.sum(Entry.amount_jpy)).where(
                Entry.kind == EntryKind.settlement, Entry.to_member_id.is_not(None)
            )
        ).group_by(Entry.to_member_id, Entry.payer_id)
    )
    for to_id, payer_id, total in paid:
        key = (to_id, payer_id)
        debts[key] = debts.get(key, 0) + int(total or 0)

    return {k: v for k, v in debts.items() if v}


def _edited_after_cut(
    session: Session, statement: Statement | None, rows: list[dict[str, Any]], live_total: int
) -> dict[str, Any] | None:
    """这张账单出完之后，数字还是不是当初那份。

    不锁定历史（余额全局累计，改了也不会算错钱），但**必须让改动可见** ——
    否则下一张账单上冒出来的「上期结转」没人解释得清。

    两种都要认：
      * 改的是**这张单子上的账** —— 合计当场变了
      * 改的是**更早那张单子上的账** —— 这张一笔没动，可「上期结转」跟着变，
        于是每个人的结余都不一样了。只盯前一种的话，六月的账单会在七月的
        账被改之后悄悄换一组数字，而它上面什么提示都没有
    """
    if statement is None:
        return None
    # **一条聚合，不要逐条 get。** 原来是把 `at > cut_at` 的审计日志整行捞出来
    # （只用得上 target_id，却把 before_json/after_json 两个 JSON blob 一起反序列化），
    # 再对每一条调两次 `session.get(Entry, ...)` —— 两次不会被 identity map 挡掉：
    # 它存的是**弱引用**，推导式里第一次 get 的返回值当场没人持有就被回收了。
    # 5 年规模的库上实测 503 次 SQL / 71ms，而且随「改过多少笔账」无上界地涨
    after_cut = (
        AuditLog.target_table == "entry",
        AuditLog.at > statement.cut_at,
        AuditLog.action.in_(["update", "delete", "restore"]),
    )
    touched = session.exec(
        select(Entry).where(
            Entry.id.in_(select(AuditLog.target_id).where(*after_cut)), Entry.statement_id == statement.id
        )
    ).all()
    changed = _really_changed(session, touched, after_cut) if touched else []

    snapshot = statement.snapshot_json or {}
    frozen_closing = {r["member_id"]: r["closing"] for r in snapshot.get("members", [])}
    live_closing = {r["member_id"]: r["closing"] for r in rows}
    # **成员取并集、缺的按 0。** 只遍历冻结快照里有的人的话，出账时已经搬走又结清
    # （所以没占行）的两个人之间一笔旧账被改，这张会多出两行而不标。
    # 快照里压根没有每人行（出账那一刻自己算快照时就是这样）没法比，不算漂
    moved = [
        {"member_id": m, "frozen_closing": frozen_closing.get(m, 0), "live_closing": live_closing.get(m, 0)}
        for m in dict.fromkeys([*live_closing, *frozen_closing])
        if live_closing.get(m, 0) != frozen_closing.get(m, 0)
    ] if frozen_closing else []
    drifted = bool(moved)

    if not changed and not drifted:
        return None
    return {
        "count": len(changed),
        "frozen_total": snapshot.get("total_expense"),
        # build_bill 手里就有这张的实时合计，不用再把它的账目查一遍
        "live_total": live_total,
        # 这张单子自己一笔没动，是更早那张被改了才漂的
        "from_earlier": not changed and drifted,
        # 只给件数和合计的话，「只改了分摊」会写成「当初 ¥30,000，现在 ¥30,000」，
        # 而每个人到底差了多少、改的是哪几笔、谁改的，一样都说不出来
        "members": moved,
        "entries": changed,
        # 是哪几张更早的单子在这张出账之后被改了，害得这张跟着漂。查不出来就是空的 ——
        # 界面退回笼统那句，不瞎指
        "sources": _drift_sources(session, statement, after_cut) if drifted else [],
    }


def _really_changed(
    session: Session, touched: list[Entry], after_cut: tuple[Any, ...]
) -> list[dict[str, Any]]:
    """出账之后动过的这几笔里，**现在和出账那一刻真不一样**的那几笔（逐笔给出前后金额和谁改的）。

    只数「有过改动记录」的话，原样点一次「保存」、删了又点「撤销」、改了又改回来，
    那张已经发进群里的账单都会永远挂着「当初 ¥30,000，现在 ¥30,000」。
    出账那一刻的样子就是出账之后**第一条**审计的 before（restore 那条没有 before：
    出账时它是删掉的状态）。只看出账后被动过的那几笔，平时是 0 笔，不多查。
    「谁改的」是出账之后动过它的**所有人**（去重），不只是第一个。
    """
    ids = [e.id for e in touched]
    first = (
        select(func.min(AuditLog.id)).where(*after_cut, AuditLog.target_id.in_(ids)).group_by(AuditLog.target_id)
    )
    at_cut = {a.target_id: a.before_json for a in session.exec(select(AuditLog).where(AuditLog.id.in_(first)))}
    by: dict[int, list[int]] = {}
    for target_id, member_id in session.exec(
        select(AuditLog.target_id, AuditLog.member_id)
        .where(*after_cut, AuditLog.target_id.in_(ids))
        .order_by(AuditLog.id)
    ):
        if member_id is not None and member_id not in by.setdefault(target_id, []):
            by[target_id].append(member_id)
    shares: dict[int, dict[str, int]] = {i: {} for i in ids}
    for entry_id, member_id, amount in session.exec(
        select(EntryShare.entry_id, EntryShare.member_id, EntryShare.amount_jpy).where(EntryShare.entry_id.in_(ids))
    ):
        shares[entry_id][str(member_id)] = amount

    out: list[dict[str, Any]] = []
    for e in touched:
        now = audit.entry_snapshot(e, shares[e.id])   # 和审计写进去的 before 同一个形状
        was = at_cut.get(e.id)
        if was is None:
            same = now["deleted_at"] is not None
        else:
            # updated_at、version 每动一次都变，不算内容；出账之后才加的列老记录里没有，不比
            same = all(now.get(k) == v for k, v in was.items() if k not in ("updated_at", "version"))
        if same:
            continue
        out.append({
            "entry_id": e.id,
            "title": e.title,
            "category_id": e.category_id,
            "before_amount": was.get("amount_jpy") if was else None,
            "after_amount": e.amount_jpy,
            "deleted": e.deleted_at is not None,
            "by": by.get(e.id, []),
        })
    return out


def _drift_sources(session: Session, statement: Statement, after_cut: tuple[Any, ...]) -> list[int]:
    """这张出账之后，哪几张**更早的**单子上的账真被改了（这张的上期结转因此而变）。

    和 _really_changed 同一个判据，只是拿**这张**的出账时刻当基准：
    更早那张里某笔在这张出账后改了又改回，不算来源。只在漂了的时候查，平时不查。
    """
    earlier = _earlier_ids(session, statement)
    if not earlier:
        return []
    touched = session.exec(
        select(Entry).where(
            Entry.id.in_(select(AuditLog.target_id).where(*after_cut)), Entry.statement_id.in_(earlier)
        )
    ).all()
    if not touched:
        return []
    home = {e.id: e.statement_id for e in touched}
    return sorted({home[c["entry_id"]] for c in _really_changed(session, touched, after_cut)})


def list_totals(session: Session) -> dict[int, int]:
    """每张账单的支出合计，一次查完。

    列表页每一行都要这个数。原来是逐张逐笔加，60 张就是 60 次
    全表扫 —— 实测 5 年规模下 /api/statements 要 51ms，而它是**每次打开账单页
    都调**的那个接口。
    """
    rows = session.exec(
        select(Entry.statement_id, func.sum(Entry.amount_jpy))
        .where(
            Entry.deleted_at.is_(None),
            Entry.statement_id.is_not(None),
            Entry.kind == EntryKind.expense,
        )
        .group_by(Entry.statement_id)
    )
    return {sid: int(total or 0) for sid, total in rows}


def list_settled(session: Session, statements: list[Statement]) -> dict[int, bool]:
    """每张账单结清了没有，一次查完。

    判据和 settlement_progress 是同一份（_covers、_covers_now），只是转账只查一次、在内存里按张分；
    冻结方案没付够的那几张要的「改后的账」也只查一次，按出账先后往上累加 —— 账单会一直变多，
    不能一张查一遍。
    """
    transfers = _transfer_rows(session)
    paid = {st.id: _paid_since(transfers, st.cut_at) for st in statements}
    out = {st.id: _covers(paid[st.id], _frozen_plan(st)) for st in statements}
    if all(out.values()):
        return out
    debts = _debts_by_statement(session)
    upto: dict[tuple[int, int], int] = {}
    # 累加要从头一张开始，不管这次问的是哪几张
    for sid in session.exec(select(Statement.id).order_by(Statement.cut_at, Statement.id)):
        for pair, amount in debts.get(sid, {}).items():
            upto[pair] = upto.get(pair, 0) + amount
        if out.get(sid) is False:
            out[sid] = _covers_now(paid[sid], upto)
    return out


# ------------------------------------------------ 「已结清」的判据


def _frozen_plan(statement: Statement) -> list[Transfer]:
    return [Transfer(**t) for t in (statement.snapshot_json or {}).get("transfers") or []]


def _transfer_rows(session: Session) -> list[tuple[dt.datetime, int, int, int]]:
    """全部没删的转账：(记账时刻, 转出, 转入, 金额)。四列就够，不造 ORM 对象"""
    return list(
        session.exec(
            select(Entry.created_at, Entry.payer_id, Entry.to_member_id, Entry.amount_jpy).where(
                Entry.kind == EntryKind.settlement,
                Entry.deleted_at.is_(None),
                Entry.to_member_id.is_not(None),
            )
        )
    )


def _paid_since(rows: list[tuple[dt.datetime, int, int, int]], cut_at: dt.datetime) -> dict[tuple[int, int], int]:
    """出账之后每一对一共转了多少。出账前的转账已经算在那张自己的方案里了"""
    paid: dict[tuple[int, int], int] = {}
    for created, frm, to, amount in rows:
        if created > cut_at:
            paid[frm, to] = paid.get((frm, to), 0) + amount
    return paid


def _covers(paid: dict[tuple[int, int], int], plan: list[Transfer]) -> bool:
    """这份方案里每一对都付够了。空方案（没人要转钱）算付够"""
    return all(paid.get((t.from_id, t.to_id), 0) >= t.amount for t in plan)


def _covers_now(paid: dict[tuple[int, int], int], debts: dict[tuple[int, int], int]) -> bool:
    """冻结方案没付够时再看一眼：按**改过之后**的账重算，付够了没有。

    出账后把一笔改小了，大家照新方案还清，冻结方案那几行却永远差一截 —— 那张单子从此一直
    挂着「没结清」。debts 是这张和更早那些单子**此刻**的逐对债权（_pair_debts 那种形状）。
    两种算法都试：谁也说不准他们当时照着哪一种转的（simplify_debts 随时能改）。
    放宽不出错：两种方案和此刻的净额完全对得上，只还一半不可能碰巧盖住其中任何一种。
    """
    if _covers(paid, plan_pairwise(debts)):
        return True
    net: dict[int, int] = {}
    for (debtor, creditor), amount in debts.items():
        net[debtor] = net.get(debtor, 0) - amount
        net[creditor] = net.get(creditor, 0) + amount
    return _covers(paid, plan_simplified(net))


def _debts_by_statement(session: Session) -> dict[int, dict[tuple[int, int], int]]:
    """每张单子自己的账此刻是谁欠谁多少：{账单: {(欠的人, 垫的人): 金额}}。一条聚合。

    转账不用另算：它的分摊全记在转入人头上，「转入人欠转出人」正好就是反向抵消（同 _pair_debts）。
    """
    out: dict[int, dict[tuple[int, int], int]] = {}
    for sid, debtor, creditor, total in session.exec(
        select(Entry.statement_id, EntryShare.member_id, Entry.payer_id, func.sum(EntryShare.amount_jpy))
        .join(Entry, Entry.id == EntryShare.entry_id)
        .where(Entry.deleted_at.is_(None), Entry.statement_id.is_not(None))
        .group_by(Entry.statement_id, EntryShare.member_id, Entry.payer_id)
    ):
        out.setdefault(sid, {})[debtor, creditor] = int(total)
    return out


# ------------------------------------------------------------------ 出账

#: 「照上期」（monthly.carry_same_as_last）和出账共用的一把锁，同一时刻只许其中一件在跑。
#: carry 是「核 after_statement_id → 读本期有哪几项 → 把缺的记上」，中间隔着好几十毫秒；
#: 只有 carry 自己拿锁的话，别的手机的出账正好在「核完」和「读本期」之间提交，
#: 草稿一下子空了 —— 房租被当成本期还没记，记进了**下一期**，这边紧接着的出账又 409
#: 「这次什么都没动」，可下一期的房租已经在那儿了。两件串起来，carry 要么看得见新的那张
#: （409、一笔不记），要么整个跑在出账之前（记上的房租跟着这次出账走）。
#: 服务是单端口单进程（见 main.py 的 _daily_backup），一把进程内的锁就够。
#: RLock：拿着锁的那一步里再调到另一件也不会把自己锁死
period_lock = threading.RLock()


def cut_statement(
    session: Session,
    *,
    actor_id: int | None,
    label: str | None = None,
    include_monthly: bool = True,
    on: dt.date | None = None,
    after_statement_id: int | None = None,
) -> Statement:
    """出账单：把这一刻之前没出账的账目归到一张单子上，并冻结快照。

    `include_monthly=False` 时**把固定费留在草稿里**，只出日常那部分 ——
    月中想把日用品先结一轮、又不想等水电煤账单的时候用。

    `on` 只给种子/测试用来铺时间线，正常就是今天（JST）。

    `after_statement_id`：手机上看到的最近一张账单（没出过账给 0）。给了就在写事务里核一遍，
    对不上 ＝ 刚有人出过账，这边拿的是旧对话框，409 bill_changed、什么都不出。
    不给就不核（旧版前端）。

    整个拿着 period_lock 跑（理由见那把锁）。
    """
    with period_lock:
        return _cut(session, actor_id=actor_id, label=label, include_monthly=include_monthly,
                    on=on, after_statement_id=after_statement_id)


def _cut(
    session: Session,
    *,
    actor_id: int | None,
    label: str | None,
    include_monthly: bool,
    on: dt.date | None,
    after_statement_id: int | None,
) -> Statement:
    entries = unbilled(session)
    monthly_ids = {
        c.id
        for c in session.exec(select(Category).where(Category.monthly == True))  # noqa: E712
    }
    if not include_monthly:
        entries = [e for e in entries if e.category_id not in monthly_ids]
    if not entries:
        raise BillError("nothing_to_cut", "现在没有待出账的账目")

    today = on or today_jst()
    # 固定费不按「哪天填的」记 —— 家賃这种根本没有填入日，它就是这张账单的一项。
    # 出账那一刻统一盖成出账日：账目里一张账单的固定费并成一块，不再散在整个月。
    # 日常开销不动，几号买的日用品是真事。
    # 盖掉的原日期记进出账那一条审计（不给每笔另写一条 update：那条的时间晚于 cut_at，
    # 会让每张带固定费的账单都挂上「出账后被改过」）
    stamped: dict[str, str] = {}
    for e in entries:
        if e.category_id in monthly_ids:
            if e.date != today:
                stamped[str(e.id)] = e.date.isoformat()
            e.date = today
            session.add(e)

    dates = [e.date for e in entries]
    # 起始日跟 build_bill 一个口径：上一次出账那天。头一张才从第一笔算起
    prev = session.exec(select(Statement).order_by(Statement.cut_at.desc())).first()
    statement = Statement(
        # **不在这儿拼展示文案。** 拼出来的是简体中文，而它会被写进库里 ——
        # 日文界面上那张账单的标题从此永远是「8/30 出账」，改代码也救不回来。
        # 留空，前端按 cut_at 用 i18n 渲染（src/statement.ts）
        label=label or "",
        cut_at=now_utc(),
        covers_from=dt.date.fromisoformat(_covers_from(prev, dates) or min(dates).isoformat()),
        covers_to=max(dates),
        cut_by=actor_id,
    )
    session.add(statement)
    session.flush()
    # **出账时刻要在拿到写锁之后再盖。** 上面那个 now_utc() 是锁外取的：正好有人在改一笔草稿，
    # 他的审计时间晚于这个时刻、却先拿到锁提交了 —— 这张单子一出来就永久挂着
    # 「出账后被改过 1 处：当初 ¥9,000，现在 ¥9,000」（同时发起时实测 12%）。
    # 第二个 flush 要显式写：靠后面那条 UPDATE 顺手 autoflush 也写得进去，
    # 但它后面紧跟 expire_all()，哪天那条改成 Core 写法，没刷出去的时间戳就悄悄丢了
    statement.cut_at = now_utc()
    session.flush()
    if after_statement_id is not None:
        # 和认领在同一个写事务里核：两边同时点，后到的这一边要等前一边提交完才走到这里
        latest = latest_statement_id(session, exclude=statement.id)
        if latest != after_statement_id:
            session.rollback()
            raise BillError("bill_changed", "刚有人出过账了，刷新一下再看", latest=latest)

    # **归期要做成一条带条件的 UPDATE。** 原来是逐条 `e.statement_id = statement.id`，
    # 而 unbilled() 那次 SELECT 根本不在写事务里（pysqlite 读不开事务）：
    # 两次出账重叠时两边读到同一批账目，后提交的把它们全抢走，先出的那张
    # 一笔账都不剩 —— 可它的快照还冻结着全额，从此在列表里挂着 ¥0 / 未结清，
    # 还会当上下一张的 prev，把覆盖期和「固定费默认不带」一起带歪。
    # 手机上出账按钮点两下就够复现。
    # flush() 已经把连接推进写事务，所以这条 UPDATE 自带串行化保证。
    ids = [e.id for e in entries]
    claimed = session.execute(
        sa_update(Entry)
        .where(Entry.id.in_(ids), Entry.statement_id.is_(None))
        # version 跟着 +1：出账前打开的编辑页、固定费面板手里拿的 version 全部作废。
        # 不推进的话它们照样改得进去 —— 改的是一张刚发进群里的账单，而屏幕上以为
        # 自己在改草稿
        .values(statement_id=statement.id, version=Entry.version + 1)
        .execution_options(synchronize_session=False)
    ).rowcount
    if claimed != len(ids):
        # 连同上面那批固定费的日期覆盖一起回滚 —— 那同样是对陈旧行的无条件写
        session.rollback()
        raise BillError("nothing_to_cut", "刚才已经有人出过账了，刷新一下再看")
    session.expire_all()   # bulk UPDATE 绕过了身份映射，手里那份 statement_id 还是旧的

    # 快照里不存结算进度：它是**实时**的（转账是出账之后才发生的），
    # 而快照算在 snapshot_json 还没写入的那一刻，plan 为空会被当成「已结清」，
    # 冻结下来就是个假值，早晚误导人
    snapshot = build_bill(session, statement)
    # settlement_progress 返的每一项都要 pop —— 漏一个就在快照里冻下一份假进度。
    # 加字段的时候很容易只记得改 settlement_progress 忘了改这儿（settled_paid
    # 就是这么漏过一次的），所以这里按它的返回值来，不手抄字段名
    for key in settlement_progress(session, None):
        snapshot.pop(key, None)
    # 这一张结没结固定费。「不含固定费」的小账不是一期的边界（见 last_monthly_cut）
    snapshot["include_monthly"] = include_monthly
    # 出账那一刻面板上是哪几项：没归档的全部，加上归档了但这张还挂着钱的。
    # 没填的那几项按 ¥0 结，账单上也照样列着（见 billed_monthly_ids）
    with_money = {e.category_id for e in entries if e.category_id in monthly_ids}
    snapshot["monthly_ids"] = [
        c.id
        for c in session.exec(
            select(Category).where(Category.monthly == True).order_by(Category.display_order, Category.id)  # noqa: E712
        )
        if not c.archived or c.id in with_money
    ] if include_monthly else []
    statement.snapshot_json = snapshot
    session.add(statement)
    audit.write(session, actor_id, "cut_statement", "statement", statement.id,
                None, {"label": statement.label, "entries": len(entries), "stamped": stamped})
    session.commit()
    session.refresh(statement)
    return statement


# ------------------------------------------------- 「确认已完成」

#: 「算此刻还差多少 → 记账」必须是一步。服务是单进程（README 部署那一行），
#: 一把进程内的锁就够 —— 和 period_lock 同一个做法
_confirm_lock = threading.Lock()


def pair_left(session: Session, statement: Statement | None, from_id: int, to_id: int) -> int:
    """这张单子上 from → to 那一笔**此刻**还该转多少。和前端 BillView 的 leftOf 同一口径：

      * 「这一笔还剩多少」＝ 方案额 − 出账后已经转过的；
      * 「这一对此刻还欠多少」＝ 实时方案里同一对的金额，**不在实时方案里就是 0** ——
        出账之后大家换了条路结清（现金、并单转、经第三人），这一对就再也不会走钱。
    两头取小。方案里没有这一对也是 0。
    """
    b = build_bill(session, statement)
    for i, t in enumerate(b["transfers"]):
        if t["from_id"] == from_id and t["to_id"] == to_id:
            paid = b["settled_paid"][i] if i < len(b["settled_paid"]) else 0
            live = next(
                (x["amount"] for x in b["live_transfers"] if x["from_id"] == from_id and x["to_id"] == to_id),
                0,
            )
            return max(0, min(t["amount"] - paid, live))
    return 0


def confirm_transfer(
    session: Session,
    *,
    statement: Statement | None,
    from_id: int,
    to_id: int,
    amount: int,
    expect_left: int,
    on: dt.date,
    actor_id: int | None,
) -> Entry:
    """在账单上点「确认已完成」＝ 记一笔 from → to 的转账。

    原来前端直接 POST 一笔转账，后端什么都不查：转出方和转入方**各点一次**
    （两个人都觉得该由自己来点），或者对话框的「确定」被连点两下，
    账本里就多出一笔一模一样的钱 —— 实测 B 从欠 10,000 变成倒被欠 9,000。

    现在前端要带上「我打开对话框时看到还差多少」（expect_left）。锁里按同一口径
    重算，**对不上就不记**：有人刚记过一笔（或者另一台设备刚点过），
    这边拿到 409 和新的数，重取之后让人自己看一眼。金额本身不设上限 ——
    真多转了就该照实记，差额自然成了反方向的债。
    """
    with _confirm_lock:
        left = pair_left(session, statement, from_id, to_id)
        if left != expect_left:
            raise BillError("transfer_changed", "transfer progress changed", left=left)
        if left == 0:
            raise BillError("transfer_changed", "nothing left to transfer", left=0)
        return ledger.create_entry(
            session,
            actor_id=actor_id,
            kind=EntryKind.settlement,
            on=on,
            amount=amount,
            payer_id=from_id,
            to_member_id=to_id,
            # 审计里留一笔「这是在哪张单子上点的确认、当时看到还差多少」，
            # 否则它和手记的转账长得一模一样
            audit_via={
                "kind": "confirm",
                "statement_id": statement.id if statement else None,
                "expect_left": expect_left,
            },
        )


def settlement_progress(session: Session, statement: Statement | None) -> dict[str, Any]:
    """这张账单开出来的转账，记完了几笔。

    判据是「按这张单子的方案，该给的钱后来给够了没有」：出账之后记的转账，
    按「谁给谁」配对累加，每一对都够了就算结清 —— 也就是用户说的
    「转账按钮都点过了」。冻结方案没付够、但按改过之后的账重算付够了的，也算结清
    （_covers_now）；这时 settled_transfers / settled_paid 仍照冻结方案逐行说，不跟着变绿。

    **不拿下一张的出账时刻当上界。** 原来是那么写的，于是「拖到下一张出账之后
    才还钱」这条最常见的路径永远点不亮：那张单子的方案是冻结的（钱到账它也不会变），
    settled_transfers 里那一格于是永远是 False。用户看不到任何变化，
    多半会照着屏幕再转一次 —— 这一屏的全部作用就是防这件事。

    代价说清楚：它意味着**旧单子的绿灯会被后来的钱追认**（B 为了还这一期的
    11,000 转过去，上一期那笔 10,000 也会跟着亮）。债权本来就是全局累计的，
    这个语义说得通；真要更严就得按「这一对之间的净债权是否已清」算，那是另一套。

    只看方案里出现的那几对：别把下一期新冒出来的别的转账算进这一张。
    """
    if statement is None:
        return {"settled": False, "settled_transfers": [], "settled_paid": []}
    plan = _frozen_plan(statement)
    paid = _paid_since(_transfer_rows(session), statement.cut_at)
    # 顺手把「已经转了多少」也给出去：界面要拿它算「还差多少」。
    # 原来只给一个布尔，于是部分还款之后「确认已完成」还预填全额，
    # 再按一次就重复记了一整笔
    amounts = [paid.get((t.from_id, t.to_id), 0) for t in plan]
    done = [amounts[i] >= t.amount for i, t in enumerate(plan)]
    settled = all(done) or _covers_now(paid, _pair_debts(session, statement))
    return {"settled": settled, "settled_transfers": done, "settled_paid": amounts}

