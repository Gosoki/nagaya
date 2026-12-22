"""「逐笔轮转」：除不尽的 1 円给到此刻担得最少的人（core/rotate）。"""

from __future__ import annotations

import datetime as dt
import random

import pytest
from sqlmodel import Session, select

from app.models import Entry, EntryKind, EntryShare
from app.services import settings as settings_svc
from app.services.audit import entry_snapshot
from app.services.ledger import create_entry, delete_entry, rounding_drift, update_entry

ON = dt.date(2026, 9, 10)


@pytest.fixture(autouse=True)
def _rotate(session: Session) -> None:
    settings_svc.set_(session, "remainder_to", "rotate")


def shares(session: Session, e: Entry) -> dict[int, int]:
    return {s.member_id: s.amount_jpy for s in session.exec(select(EntryShare).where(EntryShare.entry_id == e.id))}


def buy(session: Session, who, amount: int, **kw) -> Entry:  # noqa: ANN001
    kind = EntryKind.income if amount < 0 else EntryKind.expense
    return create_entry(session, actor_id=who.id, kind=kind, on=ON, amount=amount, payer_id=who.id, **kw)


def spread(session: Session) -> float:
    d = rounding_drift(session)
    return float(max(d.values()) - min(d.values())) if d else 0.0


def test_the_odd_yen_goes_round_even_when_other_entries_come_in_between(session: Session, members) -> None:
    """原来按序号取模：每两笔除不尽的之间隔两笔别的，那 1 円就次次落在同一个人头上"""
    a, b, _ = members
    got = []
    for _ in range(6):
        e = buy(session, a, 100)
        got.append(next(m for m, v in shares(session, e).items() if v == 34))
        buy(session, a, 300)
        create_entry(session, actor_id=a.id, kind=EntryKind.settlement, on=ON, amount=500, payer_id=a.id, to_member_id=b.id)
    assert sorted(got[:3]) == sorted(got[3:]) == [m.id for m in members]


def test_the_total_drift_stays_within_a_yen_whatever_is_recorded(session: Session, members) -> None:
    rng = random.Random(7)
    for _ in range(150):
        who = rng.choice(members)
        e = buy(session, who, rng.choice([1, -1]) * rng.randint(1, 9_999))
        assert sum(shares(session, e).values()) == e.amount_jpy
        assert spread(session) <= 1.0


def test_uneven_rules_and_deletes_are_made_up_for_later(session: Session, members) -> None:
    """2:1:1、有人不参与、删掉的，差出来的由后面平分的账补回来"""
    a, b, c = members
    rng = random.Random(3)
    for i in range(60):
        rule = rng.choice([
            None,
            {"mode": "ratio", "weights": {str(a.id): 2, str(b.id): 1, str(c.id): 1}},
            {"mode": "ratio", "weights": {str(a.id): 1, str(b.id): 1, str(c.id): 0}},
        ])
        e = buy(session, a, rng.randint(1, 9_999), rule=rule)
        if i % 7 == 0:
            delete_entry(session, e, actor_id=a.id)
    for _ in range(6):
        buy(session, a, 100)
    assert spread(session) <= 1.0


def test_two_people_take_turns_when_the_third_sits_out(session: Session, members) -> None:
    """权重 0 的人原来也占着轮转的位子，1:1:0 的零头是 2:1，不是轮流"""
    a, b, c = members
    rule = {"mode": "ratio", "weights": {str(a.id): 1, str(b.id): 1, str(c.id): 0}}
    got = [next(m for m, v in shares(session, buy(session, a, 101, rule=rule)).items() if v == 51) for _ in range(6)]
    assert got.count(a.id) == got.count(b.id) == 3


def test_editing_keeps_the_same_person(session: Session, members) -> None:
    a, *_ = members
    buy(session, a, 100)
    e = buy(session, a, 100)
    before, seed = shares(session, e), e.rotate_seed
    buy(session, a, 100)
    e = update_entry(session, e, actor_id=a.id, version=e.version, fields={"title": "改个备注"})
    assert shares(session, e) == before and e.rotate_seed == seed


def test_entries_from_before_keep_using_their_number(session: Session, members) -> None:
    """升级之前记的账没存种子：改个备注，分摊一円都不能挪"""
    a, *_ = members
    for _ in range(3):
        e = buy(session, a, 100)
        e.rotate_seed = None
        session.add(e)
        session.commit()
        e = update_entry(session, e, actor_id=a.id, version=e.version, fields={"amount_jpy": 400})
        ids = [m.id for m in members]
        lucky = ids[(-e.id) % 3]
        assert shares(session, e) == {i: 134 if i == lucky else 133 for i in ids}
        assert e.rotation == e.id


def test_the_seed_never_enters_the_audit_shape(session: Session, members) -> None:
    """老快照里没有这个键：进了的话，出过账的单子会全被判成「出账后被改过」"""
    e = buy(session, members[0], 100)
    assert e.rotate_seed is not None
    assert "rotate_seed" not in entry_snapshot(e, {})


def test_the_api_hands_out_the_seed_the_preview_needs(client, auth, session: Session, members) -> None:  # noqa: ANN001
    old = buy(session, members[0], 100)
    old.rotate_seed = None
    session.add(old)
    session.commit()
    new = buy(session, members[0], 100)
    rows = {r["id"]: r["rotate_seed"] for r in client.get("/api/entries", headers=auth).json()}
    assert rows == {old.id: old.id, new.id: new.rotate_seed}
