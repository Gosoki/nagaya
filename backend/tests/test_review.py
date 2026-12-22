"""草稿账单上「要人看一眼」的那几样（GET /api/bill 的 review、opening_drift、prev_statement_id）。

要钉死的是**只标不改**：标出来的账一个数字都不许变，也不许拦出账；
以及每一样「不该报」的那半 —— 挂错的签会让人对这块提示视而不见。
点过「没问题」的全屋都不再列，那笔账一改又要重新出来。
"""

from __future__ import annotations

import datetime as dt

from sqlmodel import Session, select

from app.auth import make_token
from app.models import Category, Entry, EntryKind, EntryShare, Member
from app.services import settings as settings_svc
from app.services.bill import build_bill, cut_statement
from app.services.ledger import balances, create_entry, delete_entry, update_entry

SEP = dt.date(2026, 9, 10)


def _cat(session: Session, name: str, *, monthly: bool = False) -> Category:
    c = Category(name=name, monthly=monthly)
    session.add(c)
    session.commit()
    session.refresh(c)
    return c


def _review(session: Session) -> dict:
    return build_bill(session, None)["review"]


def _dup(x: Entry, y: Entry) -> dict:
    return {"key": f"dup:{x.id}:v{x.version}:{y.id}:v{y.version}", "a": x.id, "b": y.id}


NOTHING = {"membership_gaps": [], "possible_duplicates": [], "outliers": [], "share_edits": []}


# ------------------------------------------------- 参与人和在籍日对不上（#1）


def test_a_late_move_out_flags_the_draft_entries_still_charging_them(session: Session, members) -> None:
    """10/15 搬走、晚几天才去标：草稿里那之后的账照样算着他一份 —— 不重算，但要标出来。"""
    a, b, c = members
    food = _cat(session, "伙食")
    before = create_entry(session, actor_id=a.id, kind=EntryKind.expense, on=SEP - dt.timedelta(days=5),
                          amount=3_000, payer_id=a.id, category_id=food.id)
    after = create_entry(session, actor_id=a.id, kind=EntryKind.expense, on=SEP,
                         amount=3_000, payer_id=a.id, category_id=food.id)
    c.left_on = SEP - dt.timedelta(days=1)            # 事后补标的搬走日
    session.add(c)
    session.commit()

    gaps = _review(session)["membership_gaps"]
    assert gaps == [{"key": f"gap:{after.id}:v{after.version}:{c.id}:left_but_charged", "entry_id": after.id, "member_id": c.id, "type": "left_but_charged", "share": 1_000}]
    assert before.id not in {g["entry_id"] for g in gaps}, "搬走之前的账本来就该算他"
    # 只标不改：那一笔的分摊一分没动
    shares = dict(session.exec(
        select(EntryShare.member_id, EntryShare.amount_jpy).where(EntryShare.entry_id == after.id)
    ).all())
    assert shares == {a.id: 1_000, b.id: 1_000, c.id: 1_000}


def test_a_late_move_in_flags_the_draft_entries_that_left_them_out(session: Session, members) -> None:
    a, *_ = members
    food = _cat(session, "伙食")
    e = create_entry(session, actor_id=a.id, kind=EntryKind.expense, on=SEP,
                     amount=3_000, payer_id=a.id, category_id=food.id)
    d = Member(name="d", display_name="D", display_order=3, joined_on=SEP - dt.timedelta(days=3))
    session.add(d)
    session.commit()

    assert _review(session)["membership_gaps"] == [
        {"key": f"gap:{e.id}:v{e.version}:{d.id}:joined_not_charged", "entry_id": e.id, "member_id": d.id, "type": "joined_not_charged", "share": 0}
    ]


def test_membership_gaps_skip_what_is_supposed_to_differ(session: Session, members) -> None:
    """转账、固定费（出账时日期会被盖成出账日，D30）、帮买、点了「不参与」的人：都不报。"""
    a, b, c = members
    rent = _cat(session, "房租", monthly=True)
    create_entry(session, actor_id=a.id, kind=EntryKind.expense, on=SEP, amount=9_000,
                 payer_id=a.id, category_id=rent.id)
    create_entry(session, actor_id=c.id, kind=EntryKind.settlement, on=SEP, amount=1_000,
                 payer_id=c.id, to_member_id=a.id)
    create_entry(session, actor_id=a.id, kind=EntryKind.expense, on=SEP, amount=800, payer_id=a.id,
                 member_ids=[b.id], rule={"mode": "ratio", "weights": {str(b.id): 1}})     # 帮买
    create_entry(session, actor_id=a.id, kind=EntryKind.expense, on=SEP, amount=600, payer_id=a.id,
                 rule={"mode": "ratio", "weights": {str(a.id): 1, str(b.id): 1, str(c.id): 0}})
    c.left_on = SEP - dt.timedelta(days=1)
    session.add(c)
    session.commit()

    assert _review(session)["membership_gaps"] == []


def test_issued_bills_carry_no_review(session: Session, members) -> None:
    """已出的账单不挂：冻结的历史和 D30 改过的日期，挂上去就是永久的噪音。"""
    a, *_ = members
    create_entry(session, actor_id=a.id, kind=EntryKind.expense, on=SEP, amount=3_000, payer_id=a.id)
    st = cut_statement(session, actor_id=a.id)
    issued = build_bill(session, st)
    assert issued["review"] is None and issued["opening_drift"] is None
    assert build_bill(session, None)["review"] == NOTHING


# ----------------------------------------------------------- 疑似重复（#17）


def test_the_same_receipt_from_two_phones_is_flagged_whoever_paid(session: Session, members) -> None:
    """两台手机各记一遍同一张小票：同分类、同金额、日期差一天以内。付款人不同照样报 ——
    没设默认垫付人时各自填自己，付款人不同反倒是重复的典型样子。"""
    a, b, _ = members
    food = _cat(session, "伙食")
    x = create_entry(session, actor_id=a.id, kind=EntryKind.expense, on=SEP, amount=4_200,
                     payer_id=a.id, category_id=food.id)
    y = create_entry(session, actor_id=b.id, kind=EntryKind.expense, on=SEP + dt.timedelta(days=1),
                     amount=4_200, payer_id=b.id, category_id=food.id)
    create_entry(session, actor_id=a.id, kind=EntryKind.expense, on=SEP + dt.timedelta(days=3),
                 amount=4_200, payer_id=a.id, category_id=food.id)            # 隔了三天：不算
    create_entry(session, actor_id=a.id, kind=EntryKind.expense, on=SEP, amount=4_201,
                 payer_id=a.id, category_id=food.id)                          # 金额不同
    assert _review(session)["possible_duplicates"] == [_dup(x, y)]
    # 只标不删：账照样都在
    assert len(build_bill(session, None)["members"]) == 3
    assert build_bill(session, None)["entry_count"] == 4


def test_duplicate_window_is_a_setting_and_zero_turns_it_off(session: Session, members) -> None:
    a, *_ = members
    food = _cat(session, "伙食")
    for day in (0, 2):
        create_entry(session, actor_id=a.id, kind=EntryKind.expense, on=SEP + dt.timedelta(days=day),
                     amount=500, payer_id=a.id, category_id=food.id)
    assert _review(session)["possible_duplicates"] == []
    settings_svc.set_(session, "duplicate_window_days", 2)
    assert len(_review(session)["possible_duplicates"]) == 1
    settings_svc.set_(session, "duplicate_window_days", 0)
    create_entry(session, actor_id=a.id, kind=EntryKind.expense, on=SEP, amount=500,
                 payer_id=a.id, category_id=food.id)                          # 同一天也不报：关了
    assert _review(session)["possible_duplicates"] == []


def test_a_transfer_recorded_by_both_sides_is_flagged(session: Session, members) -> None:
    """转出方和转入方各记一次 kan→go ¥5,000：余额动了两倍。方向反过来的不是同一笔。"""
    a, b, _ = members
    x = create_entry(session, actor_id=b.id, kind=EntryKind.settlement, on=SEP, amount=5_000,
                     payer_id=b.id, to_member_id=a.id)
    y = create_entry(session, actor_id=a.id, kind=EntryKind.settlement, on=SEP, amount=5_000,
                     payer_id=b.id, to_member_id=a.id)
    create_entry(session, actor_id=a.id, kind=EntryKind.settlement, on=SEP, amount=5_000,
                 payer_id=a.id, to_member_id=b.id)
    assert _review(session)["possible_duplicates"] == [_dup(x, y)]


def test_help_buys_for_two_different_people_are_not_duplicates(session: Session, members) -> None:
    """同一天替 B、替 C 各买一份 ¥680：受益人不同，不是记了两遍。新记的帮买都不挂分类，
    按分类分组的话所有帮买挤在一组里，这种就会被问「是不是记了两遍」。"""
    a, b, c = members

    def help_buy(actor: Member, for_: Member) -> Entry:
        return create_entry(session, actor_id=actor.id, kind=EntryKind.expense, on=SEP, amount=680,
                            payer_id=a.id, member_ids=[for_.id],
                            rule={"mode": "ratio", "weights": {str(for_.id): 1}})

    for_b, _ = help_buy(a, b), help_buy(a, c)
    bill = build_bill(session, None)
    assert len(bill["help_items"]) == 2
    assert bill["review"]["possible_duplicates"] == []
    # 真记重的样子：B 自己又记了一笔「A 替我买」—— 帮的是同一个人，照样要报
    again = help_buy(b, b)
    assert _review(session)["possible_duplicates"] == [_dup(for_b, again)]


def test_duplicates_ignore_fixed_costs_income_and_billed_entries(session: Session, members) -> None:
    """固定费那一行有「另有 N 笔」；收入不查；**只看草稿** —— 出过账的那笔不会被配上，
    出过账的已经发给大家了，挂上去只是噪音。"""
    a, *_ = members
    rent, food = _cat(session, "房租", monthly=True), _cat(session, "伙食")
    create_entry(session, actor_id=a.id, kind=EntryKind.expense, on=SEP, amount=4_200,
                 payer_id=a.id, category_id=food.id)
    cut_statement(session, actor_id=a.id)
    create_entry(session, actor_id=a.id, kind=EntryKind.expense, on=SEP, amount=4_200,
                 payer_id=a.id, category_id=food.id)
    for _ in range(2):
        create_entry(session, actor_id=a.id, kind=EntryKind.expense, on=SEP, amount=90_000,
                     payer_id=a.id, category_id=rent.id)
        create_entry(session, actor_id=a.id, kind=EntryKind.income, on=SEP, amount=-300,
                     payer_id=a.id, category_id=food.id)
    assert _review(session)["possible_duplicates"] == []


# ------------------------------------------------------------- 离群（#16）


def _history(session: Session, payer: Member, cat: Category, amounts: list[int]) -> None:
    for i, amount in enumerate(amounts):
        create_entry(session, actor_id=payer.id, kind=EntryKind.expense, on=SEP - dt.timedelta(days=30 + i),
                     amount=amount, payer_id=payer.id, category_id=cat.id)


def test_a_typo_ten_times_the_usual_is_flagged_but_a_small_one_is_not(session: Session, members) -> None:
    """只看偏大那头。偏小（≤ 中位数的几分之一）不判：理由见 review.outliers。"""
    a, *_ = members
    daily = _cat(session, "日用")
    _history(session, a, daily, [480, 500, 520] * 3 + [500])          # 10 笔，中位数 500
    cut_statement(session, actor_id=a.id)
    big = create_entry(session, actor_id=a.id, kind=EntryKind.expense, on=SEP,
                       amount=5_000, payer_id=a.id, category_id=daily.id)
    create_entry(session, actor_id=a.id, kind=EntryKind.expense, on=SEP,
                 amount=100, payer_id=a.id, category_id=daily.id)            # 五分之一：不标
    create_entry(session, actor_id=a.id, kind=EntryKind.expense, on=SEP,
                 amount=1_200, payer_id=a.id, category_id=daily.id)          # 大一点，正常

    flagged = {o["entry_id"]: o for o in _review(session)["outliers"]}
    assert set(flagged) == {big.id}
    assert flagged[big.id]["median"] == 500 and flagged[big.id]["ratio"] == 10
    # 只标不改
    assert build_bill(session, None)["total_expense"] == 5_000 + 100 + 1_200


def test_a_cheap_single_item_in_a_wide_category_is_not_flagged(session: Session, members) -> None:
    """日用里「一趟买好几样」和「单买一卷卫生纸」混在一起，¥158 对着 ¥1,500 上下的中位数是常态。
    原来按「五分之一以下」也标，贴近真实价位的模拟数据上四分之三的草稿都挂着这种误报。
    多打一个 0 的照样要标。"""
    a, *_ = members
    daily = _cat(session, "日用")
    _history(session, a, daily, [98, 158, 298, 798, 1_480, 1_480, 1_580, 1_980, 2_480, 2_980])  # 中位 1,530
    cut_statement(session, actor_id=a.id)
    create_entry(session, actor_id=a.id, kind=EntryKind.expense, on=SEP, title="卫生纸",
                 amount=158, payer_id=a.id, category_id=daily.id)
    typo = create_entry(session, actor_id=a.id, kind=EntryKind.expense, on=SEP,
                        amount=15_800, payer_id=a.id, category_id=daily.id)   # 1,580 多打一个 0
    assert [o["entry_id"] for o in _review(session)["outliers"]] == [typo.id]


def test_outliers_need_enough_history_and_never_count_the_entry_itself(session: Session, members) -> None:
    """历史不够 outlier_min_history 笔不判；那一笔自己不算历史 ——
    算进去的话 9 笔历史 + 它自己凑够 10 笔，门槛就形同虚设。"""
    a, *_ = members
    daily = _cat(session, "日用")
    _history(session, a, daily, [500] * 9)
    big = create_entry(session, actor_id=a.id, kind=EntryKind.expense, on=SEP,
                       amount=5_000, payer_id=a.id, category_id=daily.id)
    assert _review(session)["outliers"] == []

    _history(session, a, daily, [500])                                     # 第 10 笔
    assert [o["entry_id"] for o in _review(session)["outliers"]] == [big.id]


def test_outlier_history_window_and_deleted_entries(session: Session, members) -> None:
    """窗口外的、删掉的都不算历史。"""
    a, *_ = members
    daily = _cat(session, "日用")
    for i in range(10):                                                     # 半年多以前的 10 笔
        create_entry(session, actor_id=a.id, kind=EntryKind.expense, on=SEP - dt.timedelta(days=200 + i),
                     amount=500, payer_id=a.id, category_id=daily.id)
    create_entry(session, actor_id=a.id, kind=EntryKind.expense, on=SEP,
                 amount=5_000, payer_id=a.id, category_id=daily.id)
    assert _review(session)["outliers"] == []

    settings_svc.set_(session, "outlier_days", 250)
    assert len(_review(session)["outliers"]) == 1
    gone = entries_of_category(session, daily.id)[0]
    delete_entry(session, gone, actor_id=a.id)                             # 剩 9 笔
    assert _review(session)["outliers"] == []


def entries_of_category(session: Session, category_id: int):
    from app.models import Entry

    return list(session.exec(
        select(Entry).where(Entry.category_id == category_id, Entry.deleted_at.is_(None)).order_by(Entry.date)
    ))


def test_outliers_skip_fixed_costs_and_can_be_switched_off(session: Session, members) -> None:
    a, *_ = members
    rent, daily = _cat(session, "房租", monthly=True), _cat(session, "日用")
    _history(session, a, rent, [1_000] * 10)
    _history(session, a, daily, [500] * 10)
    create_entry(session, actor_id=a.id, kind=EntryKind.expense, on=SEP,
                 amount=120_000, payer_id=a.id, category_id=rent.id)
    big = create_entry(session, actor_id=a.id, kind=EntryKind.expense, on=SEP,
                       amount=5_000, payer_id=a.id, category_id=daily.id)
    assert [o["entry_id"] for o in _review(session)["outliers"]] == [big.id], "固定费有自己的量级闸"
    settings_svc.set_(session, "outlier_ratio", 0)
    assert _review(session)["outliers"] == []


# --------------------------------------------- 上期结转变了（#44）/ prev_statement_id


def test_draft_points_at_the_bill_whose_frozen_balances_no_longer_hold(session: Session, members) -> None:
    """改了已出账的账，草稿的上期结转跟着变 —— 草稿页上要指得出是哪张。改回去就不指了。"""
    a, *_ = members
    e = create_entry(session, actor_id=a.id, kind=EntryKind.expense, on=SEP, amount=30_000, payer_id=a.id)
    st = cut_statement(session, actor_id=a.id, label="9 月")
    assert build_bill(session, None)["opening_drift"] is None

    update_entry(session, e, actor_id=a.id, version=e.version, fields={"amount_jpy": 18_000})
    assert build_bill(session, None)["opening_drift"] == {"statement_id": st.id, "label": "9 月"}

    update_entry(session, e, actor_id=a.id, version=e.version, fields={"amount_jpy": 30_000})
    assert build_bill(session, None)["opening_drift"] is None
    assert sum(balances(session).values()) == 0


def test_draft_opening_drift_counts_members_missing_from_the_snapshot(session: Session, members) -> None:
    """搬走又结清的人不占快照的行（缺的按 0 比）：他俩之间的旧账一改，草稿照样要指出来。"""
    a, b, c = members
    e = create_entry(session, actor_id=a.id, kind=EntryKind.expense, on=SEP, amount=3_000, payer_id=a.id,
                     member_ids=[c.id], rule={"mode": "ratio", "weights": {str(c.id): 1}})
    create_entry(session, actor_id=c.id, kind=EntryKind.settlement, on=SEP, amount=3_000,
                 payer_id=c.id, to_member_id=a.id)
    cut_statement(session, actor_id=b.id)
    for m in (a, c):
        m.left_on = SEP
        session.add(m)
    session.commit()
    create_entry(session, actor_id=b.id, kind=EntryKind.expense, on=SEP + dt.timedelta(days=1),
                 amount=700, payer_id=b.id)
    st = cut_statement(session, actor_id=b.id)
    assert {r["member_id"] for r in st.snapshot_json["members"]} == {b.id}, "a、c 搬走且结清：这张不占行"

    update_entry(session, e, actor_id=b.id, version=e.version, fields={"amount_jpy": 4_000})
    assert build_bill(session, None)["opening_drift"] == {"statement_id": st.id, "label": st.label}


def test_prev_statement_id_is_the_latest_bill_or_zero(client, auth, session, members) -> None:
    a, *_ = members
    assert client.get("/api/bill", headers=auth).json()["prev_statement_id"] == 0
    create_entry(session, actor_id=a.id, kind=EntryKind.expense, on=SEP, amount=1_000, payer_id=a.id)
    st = cut_statement(session, actor_id=a.id)
    body = client.get("/api/bill", headers=auth).json()
    assert body["prev_statement_id"] == st.id
    assert body["review"] == NOTHING
    assert body["opening_drift"] is None
    issued = client.get(f"/api/statements/{st.id}/bill", headers=auth).json()
    assert issued["review"] is None


# ------------------------------------------------- 点「没问题」收走（全屋共享）


def _as(m: Member) -> dict[str, str]:
    return {"Authorization": f"Bearer {make_token(m)}"}


def test_ack_hides_it_for_everyone_until_that_entry_changes(client, session, members) -> None:
    a, b, _ = members
    food = _cat(session, "伙食")
    x, y = (create_entry(session, actor_id=a.id, kind=EntryKind.expense, on=SEP, amount=4_200,
                         payer_id=a.id, category_id=food.id) for _ in range(2))

    def listed(m: Member) -> list[str]:
        return [d["key"] for d in client.get("/api/bill", headers=_as(m)).json()["review"]["possible_duplicates"]]

    def ack(m: Member, key: str) -> int:
        return client.post("/api/review/ack", headers=_as(m), json={"key": key}).status_code

    [key] = listed(a)
    assert ack(a, key) == 204
    assert listed(a) == listed(b) == [], "一个人看过，全屋都不再列"
    assert ack(b, key) == 204, "别人已经点过了，再点一次不是错"

    undo = lambda: client.delete("/api/review/ack", headers=_as(b), params={"key": key}).status_code  # noqa: E731
    assert undo() == 204 and listed(a) == [key]
    assert undo() == 204, "撤销连点两下"

    # 改一下那笔账：旧的确认作废，重新列出来；拿着旧 key 的手机不许替人确认没看过的数
    ack(a, key)
    update_entry(session, y, actor_id=b.id, version=y.version, fields={"title": "便当"})
    [fresh] = listed(a)
    assert fresh != key
    r = client.post("/api/review/ack", headers=_as(a), json={"key": key})
    assert (r.status_code, r.json()["code"]) == (404, "not_found")
    assert client.post("/api/review/ack", json={"key": fresh}).status_code == 401


# --------------------------------------------------------- 别人改了分法


def test_a_changed_split_is_shown_only_to_the_one_who_pays_more(client, session, members) -> None:
    """真账里发生过：C 把一笔日用的分法改了，A 多担 120 円，一直到月底都没人告诉他。"""
    a, b, c = members
    food = _cat(session, "伙食")
    even = {"mode": "ratio", "weights": {str(m.id): 1 for m in members}}
    e = create_entry(session, actor_id=a.id, kind=EntryKind.expense, on=SEP, amount=1_800,
                     payer_id=a.id, category_id=food.id, rule=even)

    def edits(m: Member) -> list[dict]:
        return client.get("/api/bill", headers=_as(m)).json()["review"]["share_edits"]

    def edit(who: Member, rule: dict | None = None, **fields) -> None:
        update_entry(session, e, actor_id=who.id, version=e.version, fields=fields, rule=rule)

    edit(c, amount_jpy=3_000)
    assert edits(a) == edits(b) == [], "只改金额不报"

    edit(c, even | {"adjustments": {str(c.id): -300}})
    [got] = edits(a)
    assert (got["key"], got["entry_id"], got["by"], got["before"], got["after"]) == (
        f"split:{e.id}:v{e.version}:{a.id}", e.id, c.id, 1_000, 1_100), "按现在的金额套旧分法比"
    assert edits(c) == [], "少担了的、自己动手改的，不报"
    assert [x["key"] for x in edits(b)] == [f"split:{e.id}:v{e.version}:{b.id}"]

    # 别人那条不归我点；点了我自己的，不影响他还看得见他的
    assert client.post("/api/review/ack", headers=_as(b), json={"key": got["key"]}).status_code == 404
    assert client.post("/api/review/ack", headers=_as(a), json={"key": got["key"]}).status_code == 204
    assert edits(a) == [] and len(edits(b)) == 1

    # 之后只改标题：又列出来，但「谁、什么时候」还是改分法那一次的
    edit(b, title="便当")
    [again] = edits(a)
    assert (again["by"], again["at"]) == (c.id, got["at"])

    settings_svc.set_(session, "share_edit_min_yen", 101)
    assert edits(a) == []
    settings_svc.set_(session, "share_edit_min_yen", 0)
    assert edits(a) == [], "0 ＝ 关"
    settings_svc.set_(session, "share_edit_min_yen", 100)

    edit(a, even | {"adjustments": {str(c.id): -600}})
    assert edits(a) == [], "最后改分法的是他自己"
    assert [x["by"] for x in edits(b)] == [a.id]
    edit(c, even)
    assert edits(a) == edits(b) == [], "改回原样"


def test_someone_easing_my_own_raise_is_not_blamed_for_it(client, session, members) -> None:
    """A 自己说多担，B 后来帮他减了一点：原来从建账时算起，说成是 B 让 A 多担了 3,800"""
    a, b, _ = members
    rule = lambda n: {"mode": "ratio", "weights": {str(m.id): 1 for m in members}, "adjustments": {str(a.id): n}}  # noqa: E731
    e = create_entry(session, actor_id=b.id, kind=EntryKind.expense, on=SEP, amount=9_000, payer_id=b.id,
                     category_id=_cat(session, "伙食").id, rule=rule(0))

    def edit(who: Member, n: int) -> list[dict]:
        update_entry(session, e, actor_id=who.id, version=e.version, fields={}, rule=rule(n))
        return client.get("/api/bill", headers=_as(a)).json()["review"]["share_edits"]

    assert edit(a, 6_000) == []
    assert edit(b, 5_700) == [], "比他自己定的少，不提"
    [got] = edit(b, 6_600)
    assert (got["by"], got["before"], got["after"]) == (b.id, 7_000, 7_400), "从他自己最后定的那份算起"


def test_no_share_edits_for_transfers_or_old_exact_splits_that_no_longer_fit(session, members) -> None:
    """转账改金额时规则跟着变，那不是改分法；定额的老账连金额也改了，旧分法套不上，不比也不许炸。"""
    a, b, c = members
    t = create_entry(session, actor_id=a.id, kind=EntryKind.settlement, on=SEP, amount=1_000,
                     payer_id=a.id, to_member_id=b.id)
    update_entry(session, t, actor_id=a.id, version=t.version, fields={"amount_jpy": 9_000})
    e = create_entry(session, actor_id=a.id, kind=EntryKind.expense, on=SEP, amount=1_000, payer_id=a.id,
                     rule={"mode": "exact", "exact": {str(a.id): 1_000, str(b.id): 0, str(c.id): 0}})
    update_entry(session, e, actor_id=a.id, version=e.version, fields={"amount_jpy": 9_000},
                 rule={"mode": "ratio", "weights": {str(b.id): 1}})
    assert build_bill(session, None, viewer_id=b.id)["review"]["share_edits"] == []
