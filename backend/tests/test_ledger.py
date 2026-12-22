"""账本服务回归 —— SPEC §5 / §4.6 / §8 的硬性验收。"""

from __future__ import annotations

import datetime as dt
import json
import random
from pathlib import Path

import pytest
from sqlmodel import Session, select

from app.models import Category, Entry, EntryKind, EntryShare, Member
from app.services import settings as settings_svc
from app.services.ledger import (
    LedgerError,
    balances,
    create_entry,
    delete_entry,
    restore_entry,
    update_entry,
)

SEP = dt.date(2026, 9, 10)


def shares_of(session: Session, entry_id: int) -> dict[int, int]:
    rows = session.exec(select(EntryShare).where(EntryShare.entry_id == entry_id)).all()
    return {r.member_id: r.amount_jpy for r in rows}


def test_expense_splits_and_persists_snapshot(session, members) -> None:
    a, b, c = members
    e = create_entry(
        session, actor_id=a.id, kind=EntryKind.expense, on=SEP,
        amount=10_000, payer_id=a.id, title="日用品",
    )
    s = shares_of(session, e.id)
    assert sum(s.values()) == 10_000
    assert s == {a.id: 3334, b.id: 3333, c.id: 3333}   # 余数跟着付款人 a


def test_balances_sum_to_zero(session, members) -> None:
    """∀ 时刻，Σ 全体余额 == 0。随机 80 笔也不许破。"""
    rng = random.Random(20260921)
    for i in range(80):
        kind = rng.choice([EntryKind.expense, EntryKind.expense, EntryKind.income])
        amount = rng.randint(1, 200_000)
        create_entry(
            session, actor_id=None, kind=kind, on=SEP,
            amount=amount if kind == EntryKind.expense else -amount,
            payer_id=rng.choice(members).id,
        )
        assert sum(balances(session).values()) == 0, f"第 {i} 笔之后就不平了"


def test_settlement_zeroes_out_the_debt(session, members) -> None:
    """A 垫 120000 三人平分 → B 把钱还给 A → B 归零、A 少收那么多。"""
    a, b, c = members
    create_entry(session, actor_id=a.id, kind=EntryKind.expense, on=SEP,
                 amount=120_000, payer_id=a.id, title="房租")
    before = balances(session)
    assert before[a.id] == 80_000 and before[b.id] == -40_000

    create_entry(session, actor_id=b.id, kind=EntryKind.settlement, on=dt.date(2026, 10, 15),
                 amount=40_000, payer_id=b.id, to_member_id=a.id)
    after = balances(session)
    assert after[b.id] == 0
    assert after[a.id] == 40_000
    assert sum(after.values()) == 0


def test_income_flips_the_direction(session, members) -> None:
    """返现 3000 进了 A 的卡、三人平分 → A 欠 B、C 各 1000。"""
    a, b, c = members
    e = create_entry(session, actor_id=a.id, kind=EntryKind.income, on=SEP,
                     amount=-3_000, payer_id=a.id, title="电费返现")
    assert shares_of(session, e.id) == {a.id: -1000, b.id: -1000, c.id: -1000}
    bal = balances(session)
    assert bal[a.id] == -2_000 and bal[b.id] == 1_000 and bal[c.id] == 1_000


def test_fourth_member_does_not_touch_history(session, members) -> None:
    """**整个设计里最重要的一条**：第 4 个人搬进来，历史账一个数字都不许变。"""
    a, b, c = members
    old = create_entry(session, actor_id=a.id, kind=EntryKind.expense, on=SEP,
                       amount=10_000, payer_id=a.id)
    snapshot = shares_of(session, old.id)

    d = Member(name="d", display_name="D", display_order=3, joined_on=dt.date(2026, 10, 1))
    session.add(d)
    session.commit()
    session.refresh(d)

    assert shares_of(session, old.id) == snapshot           # 历史纹丝不动
    assert d.id not in shares_of(session, old.id)

    new = create_entry(session, actor_id=a.id, kind=EntryKind.expense,
                       on=dt.date(2026, 10, 5), amount=10_000, payer_id=a.id)
    assert len(shares_of(session, new.id)) == 4             # 新账才 4 个人分
    assert sum(shares_of(session, new.id).values()) == 10_000


def test_changing_default_rule_does_not_touch_history(session, members) -> None:
    """SPEC §4.7：改第 1 层默认值，只影响之后新建的账。"""
    a, b, c = members
    old = create_entry(session, actor_id=a.id, kind=EntryKind.expense, on=SEP,
                       amount=9_000, payer_id=a.id)
    snapshot = shares_of(session, old.id)

    settings_svc.set_(session, "default_rule",
                      {"mode": "ratio", "weights": {str(a.id): 2, str(b.id): 1, str(c.id): 0}})

    assert shares_of(session, old.id) == snapshot
    new = create_entry(session, actor_id=a.id, kind=EntryKind.expense, on=SEP,
                       amount=9_000, payer_id=a.id)
    assert shares_of(session, new.id) == {a.id: 6_000, b.id: 3_000, c.id: 0}


def test_category_rule_beats_global(session, members) -> None:
    a, b, c = members
    e = create_entry(
        session, actor_id=a.id, kind=EntryKind.expense, on=SEP,
        amount=120_000, payer_id=a.id, title="房租",
        category_rule={"mode": "exact", "exact": {str(a.id): 45_000, str(b.id): 40_000, str(c.id): 35_000}},
    )
    assert shares_of(session, e.id) == {a.id: 45_000, b.id: 40_000, c.id: 35_000}


def test_entry_rule_beats_category(session, members) -> None:
    a, b, c = members
    e = create_entry(
        session, actor_id=a.id, kind=EntryKind.expense, on=SEP, amount=9_000, payer_id=a.id,
        rule={"mode": "ratio", "equal_weight": 1, "adjustments": {str(a.id): -1000, str(b.id): 500}},
        category_rule={"mode": "exact", "exact": {str(a.id): 9_000}},
    )
    assert shares_of(session, e.id) == {a.id: 2167, b.id: 3667, c.id: 3166}   # SPEC §4.2 的例子


def test_settlement_lands_in_the_current_draft(session, members) -> None:
    """转账和别的账一样，进当前这张还没出的草稿账单。

    不再有「挂到最早的未关账账期」这种规则 —— 线是点出账单时划的，
    在那之前记的一切都在同一张草稿上。
    """
    a, b, c = members
    create_entry(session, actor_id=a.id, kind=EntryKind.expense, on=SEP,
                 amount=120_000, payer_id=a.id)
    s_ = create_entry(session, actor_id=b.id, kind=EntryKind.settlement,
                      on=dt.date(2026, 10, 15), amount=40_000, payer_id=b.id, to_member_id=a.id)
    assert s_.statement_id is None          # 还没出账
    assert balances(session)[b.id] == 0     # 但钱已经算清了


def test_editing_a_billed_entry_self_corrects(session, members) -> None:
    """已出账的账目也随便改，钱不会算错。

    余额全局累计，差额会原样出现在下一张账单的「上期结转」里 ——
    多付了就在下张扣回来，少付了就补上，不需要任何锁。
    """
    from app.services.bill import cut_statement

    a, b, c = members
    e = create_entry(session, actor_id=a.id, kind=EntryKind.expense, on=SEP,
                     amount=9_000, payer_id=a.id)
    cut_statement(session, actor_id=a.id)
    assert e.statement_id is not None

    update_entry(session, e, actor_id=a.id, version=e.version,
                 fields={"amount_jpy": 12_000})
    assert sum(balances(session).values()) == 0
    assert balances(session)[a.id] == 8_000     # 12000 − 4000


@pytest.mark.parametrize(
    "kind,amount",
    [
        (EntryKind.expense, -100),
        (EntryKind.income, 100),
        (EntryKind.settlement, -100),
        (EntryKind.expense, 0),
    ],
)
def test_sign_validation(session, members, kind, amount) -> None:
    a, b, _ = members
    with pytest.raises(LedgerError) as exc:
        create_entry(session, actor_id=a.id, kind=kind, on=SEP, amount=amount,
                     payer_id=a.id, to_member_id=b.id)
    assert exc.value.code in {"bad_sign", "zero_amount"}


def test_cannot_transfer_to_self(session, members) -> None:
    a, *_ = members
    with pytest.raises(LedgerError) as exc:
        create_entry(session, actor_id=a.id, kind=EntryKind.settlement, on=SEP,
                     amount=1_000, payer_id=a.id, to_member_id=a.id)
    assert exc.value.code == "self_transfer"


def test_member_who_left_is_not_in_new_entries(session, members) -> None:
    """退出的人不删，但新账不再算他。"""
    a, b, c = members
    c.left_on = dt.date(2026, 8, 31)
    session.add(c)
    session.commit()

    e = create_entry(session, actor_id=a.id, kind=EntryKind.expense, on=SEP,
                     amount=10_000, payer_id=a.id)
    s = shares_of(session, e.id)
    assert c.id not in s
    assert sum(s.values()) == 10_000


def test_inherited_rule_naming_someone_who_left_still_records(session, members) -> None:
    """分类默认规则是 C 还在时写的（点名了他）。C 搬走之后不碰分摊直接记：
    把 C 剔掉照记，别整笔 400 —— 前端预览早就把他剔掉了。送来的规则点名 C 照旧拒收"""
    a, b, c = members
    c.left_on = dt.date(2026, 8, 31)
    session.add(c)
    session.commit()
    rule = {"mode": "ratio", "equal_weight": 1, "adjustments": {str(a.id): 1_000, str(c.id): -1_000}}

    e = create_entry(session, actor_id=a.id, kind=EntryKind.expense, on=SEP,
                     amount=10_000, payer_id=a.id, category_rule=rule)
    assert shares_of(session, e.id) == {a.id: 5_500, b.id: 4_500}

    with pytest.raises(ValueError, match="unknown_member|不在参与人"):
        create_entry(session, actor_id=a.id, kind=EntryKind.expense, on=SEP,
                     amount=10_000, payer_id=a.id, rule=rule)


def test_audit_log_written(session, members) -> None:
    from app.models import AuditLog
    a, *_ = members
    e = create_entry(session, actor_id=a.id, kind=EntryKind.expense, on=SEP,
                     amount=1_000, payer_id=a.id)
    logs = session.exec(select(AuditLog)).all()
    assert len(logs) == 1
    assert logs[0].action == "create" and logs[0].target_id == e.id
    assert logs[0].after_json["shares"]

def test_settlement_turned_into_expense_is_split_again(session: Session, members) -> None:
    """**把转账改成支出，不能继承转账那条规则。**

    转账的规则是 {"exact": {转入人: 全额}}。拿它当分摊基准的话，
    「记错成转账了，改回日用品」这个动作会把整笔钱悄悄算到当初的转入人头上。
    """
    a, b, c = members
    e = create_entry(session, actor_id=a.id, kind=EntryKind.settlement, on=SEP,
                     amount=3_000, payer_id=a.id, to_member_id=b.id)
    assert shares_of(session, e.id) == {b.id: 3_000}

    update_entry(session, e, actor_id=a.id, version=e.version,
                 fields={"kind": EntryKind.expense, "to_member_id": None})
    assert shares_of(session, e.id) == {a.id: 1_000, b.id: 1_000, c.id: 1_000}


def test_editing_an_old_entry_after_a_new_roommate_moves_in(session: Session, members) -> None:
    """新室友搬进来之后，老账目照样改得动。

    参与人原来钉死在建账时那批人身上，于是带上新人的分摊规则一律被
    expand() 以 unknown_member 挡掉 —— 那笔账从此再也改不了。
    """
    a, b, c = members
    e = create_entry(session, actor_id=a.id, kind=EntryKind.expense, on=SEP,
                     amount=3_000, payer_id=a.id)
    d = Member(name="d", display_name="D", display_order=3, joined_on=dt.date(2026, 1, 1))
    session.add(d); session.commit(); session.refresh(d)

    rule = {"mode": "ratio", "weights": {str(a.id): 1, str(b.id): 1, str(c.id): 1, str(d.id): 1}}
    update_entry(session, e, actor_id=a.id, version=e.version, fields={"amount_jpy": 4_000}, rule=rule)
    assert shares_of(session, e.id) == {a.id: 1_000, b.id: 1_000, c.id: 1_000, d.id: 1_000}


def test_two_people_editing_the_same_entry_cannot_both_win(session: Session, members) -> None:
    """乐观锁得由数据库来判，不能靠「先读出来比一比」。

    两个人几乎同时点保存时，两边手里的 Entry 都还是旧的 version：
    读-比-写那种写法两边都觉得没冲突，于是后写的那个悄悄盖掉前一个 ——
    而写 entry 和写 entry_share 是分开两步，交错之后能留下
    Σshares ≠ amount 的账，全局余额恒等式就此破掉。
    """
    from sqlmodel import Session as RawSession

    a, *_ = members
    e = create_entry(session, actor_id=a.id, kind=EntryKind.expense, on=SEP,
                     amount=3_000, payer_id=a.id)
    session.commit()

    # 另一台手机上先改成了 5,000
    other = RawSession(session.get_bind())
    theirs = other.get(Entry, e.id)
    update_entry(other, theirs, actor_id=a.id, version=theirs.version, fields={"amount_jpy": 5_000})
    other.close()

    # 这台手机手里还是出改之前那份，version 没变 —— 必须被挡下来
    with pytest.raises(LedgerError) as caught:
        update_entry(session, e, actor_id=a.id, version=e.version, fields={"amount_jpy": 7_000})
    assert caught.value.code == "version_conflict"

    session.expire_all()
    fresh = session.get(Entry, e.id)
    assert fresh.amount_jpy == 5_000, "先到的那个人的修改不许被盖掉"
    assert sum(shares_of(session, e.id).values()) == 5_000


def test_changing_category_adopts_the_new_category_rule(session: Session, members) -> None:
    """改一笔账的分类，分摊要跟着换成新分类的默认规则。

    界面上换分类时分摊预览当场就变了；后端继续沿用旧规则的话，
    存下去的和人刚看见的不是一回事。
    """
    a, b, c = members
    cheap = Category(name="日用品", icon="x", color="#111", display_order=0)
    rent = Category(name="房租", icon="y", color="#222", display_order=1,
                    default_rule_json={"mode": "ratio", "equal_weight": 1,
                                       "adjustments": {str(a.id): 3_000, str(c.id): -3_000}})
    session.add(cheap); session.add(rent); session.commit()
    session.refresh(cheap); session.refresh(rent)

    e = create_entry(session, actor_id=a.id, kind=EntryKind.expense, on=SEP, amount=9_000,
                     payer_id=a.id, category_id=cheap.id,
                     category_rule=cheap.default_rule_json)
    assert shares_of(session, e.id) == {a.id: 3_000, b.id: 3_000, c.id: 3_000}

    update_entry(session, e, actor_id=a.id, version=e.version,
                 fields={"category_id": rent.id}, category_rule=rent.default_rule_json)
    assert shares_of(session, e.id) == {a.id: 6_000, b.id: 3_000, c.id: 0}


def test_a_deleted_entry_cannot_be_edited(session: Session, members) -> None:
    """回收站里的账改不动 —— 那边界面上已经没有它了，这边却还在重算分摊。"""
    a, *_ = members
    e = create_entry(session, actor_id=a.id, kind=EntryKind.expense, on=SEP,
                     amount=3_000, payer_id=a.id)
    stale_version = e.version
    delete_entry(session, e, actor_id=a.id)

    with pytest.raises(LedgerError) as caught:
        update_entry(session, e, actor_id=a.id, version=e.version, fields={"amount_jpy": 9_000})
    assert caught.value.code == "entry_deleted"

    # 删除也推进了 version：拿着删之前那份去改，得撞乐观锁而不是悄悄写进去
    restore_entry(session, e, actor_id=a.id)
    with pytest.raises(LedgerError) as caught:
        update_entry(session, e, actor_id=a.id, version=stale_version, fields={"amount_jpy": 9_000})
    assert caught.value.code == "version_conflict"


def test_the_remainder_follows_member_order_not_how_ids_sort_as_text(session, members) -> None:
    """余数归谁（按成员顺序）看的是 (display_order, 数值 id)，和记一笔那屏的预览同一个口径。

    按字符串排的话 "10" < "2"，成员 id 一过两位数，那 1 円就落到预览之外的另一个人头上；
    干脆不看 display_order 的话，排序号定下的「谁先」不作数。fixture 里排序号和 id
    恰好同序、id 只到 3，这两种改坏原来都测不出来。"""
    a, b, _ = members
    ten = Member(id=10, name="ten", display_name="Ten", display_order=-1, joined_on=dt.date(2026, 1, 1))
    two_tie = Member(id=12, name="tw", display_name="Tw", display_order=b.display_order,
                     joined_on=dt.date(2026, 1, 1))
    session.add_all([ten, two_tie])
    session.commit()
    settings_svc.set_(session, "remainder_to", "order")
    on = dt.date(2026, 9, 10)

    def split3(ids: list[int], amount: int) -> dict[int, int]:
        e = create_entry(session, actor_id=a.id, kind=EntryKind.expense, on=on, amount=amount,
                         payer_id=a.id, member_ids=ids,
                         rule={"mode": "ratio", "weights": {str(i): 1 for i in ids}})
        return shares_of(session, e.id)

    # 排序号最小的是 id 10：它排第一，多出来的 1 円归它
    assert split3([a.id, b.id, 10], 100) == {a.id: 33, b.id: 33, 10: 34}
    # 排序号打平（b 和 12）：按数值 id，2 在 12 前面
    assert split3([b.id, 12], 101) == {b.id: 51, 12: 50}


def _away_setup(session, members):
    """一个「伙食」分类、设成离家模式管的那一类；c 离家。"""
    a, b, c = members
    food = Category(name="伙食", monthly=False)
    other = Category(name="日用", monthly=False)
    session.add(food)
    session.add(other)
    session.commit()
    session.refresh(food)
    session.refresh(other)
    settings_svc.set_(session, "away_category_id", food.id)
    c.away = True
    session.add(c)
    session.commit()
    return food, other


def test_away_member_is_left_out_of_new_food_entries_by_default(session, members) -> None:
    """离家模式：新记一笔伙食、分摊没动过 → 离家的人默认不参与（份额 0，行还在），别人照旧均分"""
    a, b, c = members
    food, _ = _away_setup(session, members)
    e = create_entry(session, actor_id=a.id, kind=EntryKind.expense, on=SEP, amount=3_000,
                     payer_id=a.id, category_id=food.id)
    assert shares_of(session, e.id) == {a.id: 1_500, b.id: 1_500, c.id: 0}


def test_away_only_touches_that_category_and_untouched_splits(session, members) -> None:
    """别的分类、送了分摊规则（人在面板上点过）、转账、收入：都照旧"""
    a, b, c = members
    food, other = _away_setup(session, members)
    daily = create_entry(session, actor_id=a.id, kind=EntryKind.expense, on=SEP, amount=3_000,
                         payer_id=a.id, category_id=other.id)
    assert shares_of(session, daily.id)[c.id] == 1_000
    chosen = create_entry(session, actor_id=a.id, kind=EntryKind.expense, on=SEP, amount=3_000,
                          payer_id=a.id, category_id=food.id,
                          rule={"mode": "ratio", "weights": {str(a.id): 1, str(b.id): 1, str(c.id): 1}})
    assert shares_of(session, chosen.id)[c.id] == 1_000, "人把他点回来了，就照点的记"
    transfer = create_entry(session, actor_id=c.id, kind=EntryKind.settlement, on=SEP, amount=500,
                            payer_id=c.id, to_member_id=a.id)
    assert shares_of(session, transfer.id) == {a.id: 500}
    refund = create_entry(session, actor_id=a.id, kind=EntryKind.income, on=SEP, amount=-3_000,
                          payer_id=a.id, category_id=food.id)
    assert shares_of(session, refund.id)[c.id] == -1_000, "伙食的退款/返现：离家的人照分"


AWAY_CASES = json.loads(
    (Path(__file__).parents[2] / "tests" / "fixtures" / "away_cases.json").read_text(encoding="utf-8")
)["cases"]


@pytest.mark.parametrize("case", AWAY_CASES, ids=[c["name"] for c in AWAY_CASES])
def test_away_shared_fixture(session, members, case) -> None:
    """离家 + 起步规则的共享 fixture（前端 away.spec.ts 跑的是同一份）。

    走接口那条真实链：分类带默认规则、create_entry 收到 category_rule、没送 rule"""
    a, b, c = members
    ids = {"a": a.id, "b": b.id, "c": c.id, "d": max(m.id for m in members) + 100}

    def to_ids(seed):
        if seed is None:
            return None
        out = dict(seed)
        for field in ("weights", "adjustments", "exact"):
            if field in out:
                out[field] = {str(ids[k]): v for k, v in out[field].items()}
        return out

    seed = to_ids(case["seed"])
    food = Category(name="伙食", monthly=False, default_rule_json=seed)
    session.add(food)
    session.commit()
    session.refresh(food)
    settings_svc.set_(session, "away_category_id", food.id)
    settings_svc.set_(session, "remainder_to", case["remainder_to"])
    for m in members:
        m.away = any(ids[k] == m.id for k in case["away"])
        session.add(m)
    session.commit()
    e = create_entry(session, actor_id=a.id, kind=EntryKind.expense, on=SEP, amount=case["amount"],
                     payer_id=ids[case["payer"]], category_id=food.id,
                     category_rule=food.default_rule_json, rule=None,
                     member_ids=[ids[k] for k in case["keys"]])
    assert shares_of(session, e.id) == {ids[k]: v for k, v in case["expect"].items()}


def test_away_with_everyone_away_leaves_the_split_alone(session, members) -> None:
    """全员都离家：剔完没人分，不替人定谁担 —— 照常均分"""
    a, b, c = members
    food, _ = _away_setup(session, members)
    for m in (a, b):
        m.away = True
        session.add(m)
    session.commit()
    e = create_entry(session, actor_id=a.id, kind=EntryKind.expense, on=SEP, amount=3_000,
                     payer_id=a.id, category_id=food.id)
    assert shares_of(session, e.id) == {a.id: 1_000, b.id: 1_000, c.id: 1_000}


def test_away_does_nothing_when_no_category_is_set(session, members) -> None:
    """设置清空 ＝ 离家模式不剔任何人"""
    a, b, c = members
    food, _ = _away_setup(session, members)
    settings_svc.set_(session, "away_category_id", None)
    e = create_entry(session, actor_id=a.id, kind=EntryKind.expense, on=SEP, amount=3_000,
                     payer_id=a.id, category_id=food.id)
    assert shares_of(session, e.id)[c.id] == 1_000


def test_away_does_not_rewrite_entries_already_recorded(session, members) -> None:
    """开离家之前记下的伙食一个数不动；改旧账（不送规则）也不套"""
    a, b, c = members
    food = Category(name="伙食", monthly=False)
    session.add(food)
    session.commit()
    session.refresh(food)
    settings_svc.set_(session, "away_category_id", food.id)
    e = create_entry(session, actor_id=a.id, kind=EntryKind.expense, on=SEP, amount=3_000,
                     payer_id=a.id, category_id=food.id)
    c.away = True
    session.add(c)
    session.commit()
    assert shares_of(session, e.id)[c.id] == 1_000
    update_entry(session, e, actor_id=a.id, version=e.version, fields={"amount_jpy": 6_000})
    assert shares_of(session, e.id)[c.id] == 2_000


def test_an_existing_ledger_gets_the_away_category_pointed_at_food(session, members) -> None:
    """离家模式那项设置是后加的：老库第一次补上它时指到「伙食」（固定费、归档的不算）；
    用户清空之后再开机（fresh=False）不被改回去"""
    from app.init_db import default_away_category

    rent = Category(name="伙食", monthly=True)          # 同名的固定费不能被挑中
    food = Category(name="伙食", monthly=False)
    session.add(rent)
    session.add(food)
    session.commit()
    settings_svc.set_(session, "away_category_id", None)
    default_away_category(session, fresh=True)
    assert settings_svc.get(session, "away_category_id") == food.id
    settings_svc.set_(session, "away_category_id", None)
    default_away_category(session, fresh=False)
    assert settings_svc.get(session, "away_category_id") is None


# ------------------------------------------------ 改动记录


def test_history_tells_who_changed_what_from_first_to_last(client, auth, session: Session, members) -> None:
    from app.services.bill import cut_statement

    a, b, c = members
    even = {"mode": "ratio", "weights": {str(m.id): 1 for m in members}}
    e = create_entry(session, actor_id=a.id, kind=EntryKind.expense, on=dt.date(2026, 9, 10),
                     amount=1_800, payer_id=a.id, rule=even)
    update_entry(session, e, actor_id=c.id, version=e.version, fields={},
                 rule=even | {"adjustments": {str(c.id): -300}})
    cut_statement(session, actor_id=a.id)                    # 出账打的 statement_id、version 不是谁改了它
    session.refresh(e)
    update_entry(session, e, actor_id=b.id, version=e.version,
                 fields={"amount_jpy": 2_100, "title": "便当", "payer_id": b.id})
    delete_entry(session, e, actor_id=a.id)
    restore_entry(session, e, actor_id=b.id)
    delete_entry(session, e, actor_id=a.id)                  # 删掉的也能查

    r = client.get(f"/api/entries/{e.id}/history", headers=auth)
    assert r.status_code == 200
    rows = r.json()
    A, B, C = (str(m.id) for m in members)
    gone = lambda was: [{"field": "deleted", "before": was, "after": not was}]  # noqa: E731
    assert [(x["member_id"], x["action"], x["changes"]) for x in rows] == [
        (a.id, "create", []),
        (c.id, "update", [{"field": "shares", "before": {A: 600, B: 600, C: 600}, "after": {A: 700, B: 700, C: 400}}]),
        (b.id, "update", [
            {"field": "amount_jpy", "before": 1_800, "after": 2_100},
            {"field": "payer_id", "before": a.id, "after": b.id},
            {"field": "title", "before": "", "after": "便当"},
            {"field": "shares", "before": {A: 700, B: 700, C: 400}, "after": {A: 800, B: 800, C: 500}},
        ]),
        (a.id, "delete", gone(False)), (b.id, "restore", gone(True)), (a.id, "delete", gone(False)),
    ]
    assert [x["at"] for x in rows] == sorted(x["at"] for x in rows)
    assert client.get("/api/entries/99999/history", headers=auth).json()["code"] == "not_found"
    assert client.get(f"/api/entries/{e.id}/history").status_code == 401


def test_history_shares_list_only_the_people_whose_part_moved(session: Session, members) -> None:
    from app.services.audit import entry_history

    a, b, c = members
    e = create_entry(session, actor_id=a.id, kind=EntryKind.expense, on=dt.date(2026, 9, 10), amount=1_000,
                     payer_id=a.id, member_ids=[a.id, b.id],
                     rule={"mode": "ratio", "weights": {str(a.id): 1, str(b.id): 1}})
    # A 的份额没变；C 原来没有那一行，当 0
    update_entry(session, e, actor_id=a.id, version=e.version, fields={}, member_ids=[a.id, b.id, c.id],
                 rule={"mode": "ratio", "weights": {str(a.id): 2, str(b.id): 1, str(c.id): 1}})
    assert entry_history(session, e.id)[1]["changes"] == [
        {"field": "shares", "before": {str(b.id): 500, str(c.id): 0}, "after": {str(b.id): 250, str(c.id): 250}}]
