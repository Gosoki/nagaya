"""边界输入的回归。

每一条都对应一次**真实探测到的** 500 或静默写坏 —— 起一个临时实例照着打就是这些结果。
这一屏的共同主题：`_check_refs` 的 docstring 写着「不查的话会返回 500，客户端拿到
一句『服务器错误』，既看不出是哪个字段，也不知道能不能重试」。下面每个用例都是
那句话被违反的一处。
"""

from __future__ import annotations

import datetime as dt

import pytest
from fastapi.testclient import TestClient
from sqlmodel import Session, select

from app.core.rules import RuleError
from app.models import Category, Entry, EntryKind, Statement
from app.services import ledger
from app.services.bill import BillError, cut_statement

TODAY = dt.date(2026, 9, 21)


def _cat(session: Session, name: str = "日用品") -> Category:
    c = Category(name=name, monthly=False)
    session.add(c)
    session.commit()
    session.refresh(c)
    return c


# ---------------------------------------------------------------- 金额


def test_absurd_amount_is_refused_not_crashed(session: Session, members) -> None:
    """10**19 原来直接 500（OverflowError: int too large to convert to SQLite INTEGER）。

    而 10**18 更坏 —— 它**存得进去**：全局余额恒等式照样成立，每张账单的合计却
    从此带着这个数，屏幕上没有一处看得出是哪笔账错了。手滑多按几个 0 就是这下场。
    """
    a, *_ = members
    c = _cat(session)
    for bad in (10**19, ledger.MAX_AMOUNT + 1, -(ledger.MAX_AMOUNT + 1)):
        with pytest.raises(ledger.LedgerError) as e:
            ledger.create_entry(session, actor_id=a.id, kind=EntryKind.expense, on=TODAY,
                                amount=bad, payer_id=a.id, category_id=c.id)
        assert e.value.code == "amount_too_large"

    ok = ledger.create_entry(session, actor_id=a.id, kind=EntryKind.expense, on=TODAY,
                             amount=ledger.MAX_AMOUNT, payer_id=a.id, category_id=c.id)
    assert ok.amount_jpy == ledger.MAX_AMOUNT       # 上界本身要收


# ---------------------------------------------------------------- 引用


def test_rule_naming_a_stranger_is_a_400_on_patch_too(session: Session, members) -> None:
    """同一个输入走 POST 是规矩的 400，走 PATCH 原来是 500。

    改账时参与人可以从**规则自己点名的人**推出来，而那条路没有再验一次存在性：
    expand() 觉得「规则和参与人对得上」于是放行，一直撞到写 entry_share 才炸外键。
    """
    a, *_ = members
    c = _cat(session)
    e = ledger.create_entry(session, actor_id=a.id, kind=EntryKind.expense, on=TODAY,
                            amount=100, payer_id=a.id, category_id=c.id)
    with pytest.raises(ledger.LedgerError) as err:
        ledger.update_entry(session, e, actor_id=a.id, version=e.version, fields={},
                            rule={"mode": "exact", "exact": {"99999": 100}})
    assert err.value.code == "unknown_member"


# ---------------------------------------------------------------- 规则里的数字


def test_fractional_weight_is_refused_not_truncated(session: Session, members) -> None:
    """权重 0.5/0.5/1 原来被 int() 截成 0/0/1：前两人一分不出、第三人全担，零提示。

    两边的分摊引擎**本来是挡了的**（split.py 的 _require_int / split.ts 的 requireInt），
    是 expand() 抢在它们前面把证据抹掉。而 TS 那边没有 expand()，于是同一条规则
    前端预览抛错、后端静默存下 —— 正好是共享 fixture 想钉死的事。
    """
    a, b, c_ = members
    cat = _cat(session)
    with pytest.raises(RuleError) as e:
        ledger.create_entry(
            session, actor_id=a.id, kind=EntryKind.expense, on=TODAY, amount=100,
            payer_id=a.id, category_id=cat.id,
            rule={"mode": "ratio", "weights": {str(a.id): 0.5, str(b.id): 0.5, str(c_.id): 1}},
        )
    assert e.value.code == "not_integer"


@pytest.mark.parametrize("bad", [None, "1", {"a": 1}, [1], True])
def test_non_integer_weight_never_becomes_a_500(session: Session, members, bad) -> None:
    """null / 字符串 / 对象 原来让 int() 抛 TypeError，一路冒成 500。"""
    a, b, c_ = members
    cat = _cat(session)
    with pytest.raises(RuleError):
        ledger.create_entry(
            session, actor_id=a.id, kind=EntryKind.expense, on=TODAY, amount=100,
            payer_id=a.id, category_id=cat.id,
            rule={"mode": "ratio", "weights": {str(a.id): bad, str(b.id): 1, str(c_.id): 1}},
        )


# ---------------------------------------------------------------- PATCH 传 null


def test_explicit_null_on_a_required_field_is_refused(session: Session, members) -> None:
    """PATCH 里显式传 null：title 撞 NOT NULL、kind 撞金额校验，两条原来都是 500。"""
    a, *_ = members
    c = _cat(session)
    e = ledger.create_entry(session, actor_id=a.id, kind=EntryKind.expense, on=TODAY,
                            amount=100, payer_id=a.id, category_id=c.id)
    for field in ("title", "kind", "date", "payer_id", "amount_jpy", "note"):
        with pytest.raises(ledger.LedgerError) as err:
            ledger.update_entry(session, e, actor_id=a.id, version=e.version,
                                fields={field: None})
        assert err.value.code == "null_field"
    # 能清空的那几个不受影响 —— category_id 尤其要能清掉
    ledger.update_entry(session, e, actor_id=a.id, version=e.version,
                        fields={"category_id": None})
    assert session.get(Entry, e.id).category_id is None


# ---------------------------------------------------------------- 出账并发


def test_cutting_again_on_an_empty_draft_makes_no_empty_statement(session: Session, members) -> None:
    """空账单是并发出账的产物：后写的把账全抢走，先出的那张一笔不剩。

    它不会消失 —— 它会一直挂在「已出账」的翻页菜单里（¥0 / 未结清），
    还会当上下一张的 prev，把覆盖期和「固定费默认不带」一起带歪。
    """
    a, *_ = members
    c = _cat(session)
    ledger.create_entry(session, actor_id=a.id, kind=EntryKind.expense, on=TODAY,
                        amount=1000, payer_id=a.id, category_id=c.id)
    first = cut_statement(session, actor_id=a.id)
    assert len(list(session.exec(select(Entry).where(Entry.statement_id == first.id)))) == 1

    with pytest.raises(BillError) as e:
        cut_statement(session, actor_id=a.id)
    assert e.value.code == "nothing_to_cut"
    # 失败的那次一张单子都不许留下
    assert len(list(session.exec(select(Statement)))) == 1


def test_a_losing_concurrent_cut_leaves_nothing_behind(
    session: Session, members, monkeypatch: pytest.MonkeyPatch
) -> None:
    """模拟「两个人同时点」：A 读到了草稿那一批，B 抢先把它们全出进了自己那张。

    A 手里那批已经过期，走完 cut 时那条带条件的 UPDATE 一笔都认领不到 ——
    必须整个回滚：不留空单，也不留下它对固定费日期的无条件覆盖（D30）。
    原来这条用例只是连着出两次账，第二次在「草稿是空的」那一步就退了，
    和上一条走的是同一条路，真正的那道闸（claimed != len）删掉也照样绿。
    这里把 A 读到的那份旧列表塞回给它，逼它一路走到认领那一步。
    """
    from app.services import bill

    a, *_ = members
    c = _cat(session)
    rent = _cat(session, "房租")
    rent.monthly = True
    session.add(rent)
    session.commit()
    fixed = ledger.create_entry(session, actor_id=a.id, kind=EntryKind.expense, on=TODAY,
                                amount=120_000, payer_id=a.id, category_id=rent.id)
    for _ in range(2):
        ledger.create_entry(session, actor_id=a.id, kind=EntryKind.expense, on=TODAY,
                            amount=3000, payer_id=a.id, category_id=c.id)
    stale = bill.unbilled(session)                                       # A 读到的那批
    b_statement = cut_statement(session, actor_id=a.id, on=dt.date(2026, 9, 25))   # B 赢了
    stamped = session.get(Entry, fixed.id).date

    monkeypatch.setattr(bill, "unbilled", lambda s: list(stale))
    with pytest.raises(BillError) as e:
        cut_statement(session, actor_id=a.id, on=dt.date(2026, 9, 30))  # A 才醒过来
    assert e.value.code == "nothing_to_cut"
    # 和「草稿本来就是空的」那条共用一个码：靠这句话认出确实走到了认领那一步
    assert "刚才已经有人出过账了" in str(e.value)
    rows = list(session.exec(select(Statement)))
    assert [r.id for r in rows] == [b_statement.id], "不许留下空单"
    assert session.get(Entry, fixed.id).date == stamped == dt.date(2026, 9, 25), "A 盖的日期也要一起退回去"
    assert len(list(session.exec(select(Entry).where(Entry.statement_id == b_statement.id)))) == 3


# ---------------------------------------------------------------- 密码 / 分类 / 设置（走 HTTP）


def test_overlong_password_is_a_400_not_a_500(client: TestClient, auth) -> None:
    """bcrypt 只认前 72 字节，代码本来就想挡 —— 但抛的是裸 ValueError，没人接，成了 500。

    这是个中日文界面的 App，25 个汉字就是 75 字节，拿一句中文当密码最自然不过。
    """
    me = client.get("/api/auth/me", headers=auth).json()
    r = client.patch(f"/api/members/{me['id']}", headers=auth,
                     json={"password": "密" * 25, "old_password": "pw123456"})
    assert r.status_code == 400, r.text
    assert r.json()["code"] == "password_too_long"


def test_category_name_is_stripped_and_unique(client: TestClient, auth) -> None:
    assert client.post("/api/categories", headers=auth,
                       json={"name": "   "}).status_code == 400
    assert client.post("/api/categories", headers=auth,
                       json={"name": " 停车位 "}).status_code == 201
    dup = client.post("/api/categories", headers=auth, json={"name": "停车位"})
    assert dup.status_code == 409, "同名分类在界面上长得一模一样，改哪个删哪个全靠猜"
    too_long = client.post("/api/categories", headers=auth, json={"name": "长" * 65})
    assert too_long.status_code == 400 and too_long.json()["code"] == "text_too_long"


def test_unarchiving_cannot_bring_back_a_duplicate_name(client: TestClient, auth) -> None:
    """固定费面板上的「撤销删除」只发 archived:false。归档期间又建了一个同名的，
    撤销时不查重就复活出两个一模一样的分类"""
    old = client.post("/api/categories", headers=auth, json={"name": "网费"}).json()["id"]
    assert client.patch(f"/api/categories/{old}", headers=auth, json={"archived": True}).status_code == 200
    assert client.post("/api/categories", headers=auth, json={"name": "网费"}).status_code == 201
    r = client.patch(f"/api/categories/{old}", headers=auth, json={"archived": False})
    assert r.status_code == 409 and r.json()["code"] == "name_taken"


def test_category_refuses_a_broken_default_rule(client: TestClient, auth) -> None:
    """坏规则原来一声不吭地存下去，等到有人选这个分类记账时才炸 —— 而那句提示
    完全看不出跟分类设置有关。设置面板对 json 类型就是「当场试着用一下」的。"""
    r = client.post("/api/categories", headers=auth,
                    json={"name": "心电感应", "default_rule_json": {"mode": "telepathy"}})
    assert r.status_code == 400
    r = client.post("/api/categories", headers=auth,
                    json={"name": "鬼垫的", "default_payer_id": 99999})
    assert r.status_code == 400


def test_settings_reject_ids_that_point_nowhere(client: TestClient, auth) -> None:
    """member_id_or_null 原来一个校验分支都没匹配上，"不是数字" / 99999 全收。

    存进去之后固定费面板拿它当兜底垫付人，记账当场 400，而报错指向的是账目、
    不是这条设置 —— 人被卡在「记不了账」还找不到原因。
    """
    for bad in (99999, "不是数字", 3.14, [1]):
        r = client.put("/api/settings/default_payer_id", headers=auth, json={"value": bad})
        assert r.status_code == 400, f"{bad!r} 被收下了"
    assert client.put("/api/settings/default_payer_id", headers=auth,
                      json={"value": None}).status_code == 200


def test_text_and_date_have_bounds(session: Session, members) -> None:
    """备注 10k 字、日期 9999-12-31 原来都是收的。

    前者撑爆界面也把库养胖；后者会把草稿账单的覆盖期顶到 9999 年 ——
    而覆盖期就印在账单最上面那一行。
    """
    a, *_ = members
    c = _cat(session)
    mk = lambda **kw: ledger.create_entry(  # noqa: E731
        session, actor_id=a.id, kind=EntryKind.expense, on=kw.pop("on", TODAY),
        amount=100, payer_id=a.id, category_id=c.id, **kw,
    )
    with pytest.raises(ledger.LedgerError) as e:
        mk(title="あ" * (ledger.MAX_TITLE + 1))
    assert e.value.code == "text_too_long"
    with pytest.raises(ledger.LedgerError):
        mk(note="x" * (ledger.MAX_NOTE + 1))
    for bad in (dt.date(9999, 12, 31), dt.date(1900, 1, 1)):
        with pytest.raises(ledger.LedgerError) as e:
            mk(on=bad)
        assert e.value.code == "bad_date"


def test_a_huge_adjustment_cannot_explode_everyones_share(session: Session, members) -> None:
    """**逐条分摊也要有上界。**

    MAX_AMOUNT 只卡 entry.amount_jpy，而真正落库的钱是 entry_share：
    ratio 模式下 base = amount − Σadjustments，一个巨大的调整额能把每个人的应担
    打成天文数字，而**合计仍严格等于 amount** —— 于是「Σ余额≡0」「Σshares≡amount」
    两条自检全绿，屏幕上却看不出哪笔账错了。
    """
    a, b, c_ = members
    cat = _cat(session)
    weights = {str(a.id): 1, str(b.id): 1, str(c_.id): 1}
    # 规则里的每个数都在范围内（≤ 10^12），只有分下来的那几份超了 —— 只有逐条那道闸拦得住。
    # 原来这条用 10^15，在规则那一层就被 not_in_range 挡掉，断言又两个码都收：
    # 删掉逐条那道闸也照样绿
    with pytest.raises(ledger.LedgerError) as e:
        ledger.create_entry(
            session, actor_id=a.id, kind=EntryKind.expense, on=TODAY, amount=1_000,
            payer_id=a.id, category_id=cat.id,
            rule={"mode": "ratio", "weights": weights,
                  "adjustments": {str(a.id): 10**12, str(b.id): -10**12}},
        )
    assert e.value.code == "share_too_large"

    # 超出范围的规则数字在规则那一层就拦（not_in_range），两种模式都是
    with pytest.raises(RuleError) as e:
        ledger.create_entry(
            session, actor_id=a.id, kind=EntryKind.expense, on=TODAY, amount=1_000,
            payer_id=a.id, category_id=cat.id,
            rule={"mode": "ratio", "weights": weights, "adjustments": {str(a.id): 10**15}},
        )
    assert e.value.code == "not_in_range"
    with pytest.raises(RuleError) as e:
        ledger.create_entry(
            session, actor_id=a.id, kind=EntryKind.expense, on=TODAY, amount=1,
            payer_id=a.id, category_id=cat.id,
            rule={"mode": "exact", "exact": {str(a.id): 10**15, str(b.id): -10**15 + 1}},
        )
    assert e.value.code == "not_in_range"


def test_a_broken_rule_is_refused_when_it_is_saved_not_when_it_is_used(
    client: TestClient, auth
) -> None:
    """规则里的天文数字在**存规则那一刻**就该被拒，而不是等到有人拿它记第一笔账。"""
    r = client.post("/api/categories", headers=auth, json={
        "name": "天文数字", "default_rule_json": {"mode": "ratio", "equal_weight": 10**15},
    })
    assert r.status_code == 400, r.text
    r = client.put("/api/settings/default_rule", headers=auth, json={
        "value": {"mode": "ratio", "equal_weight": 1, "adjustments": {"1": 10**15}},
    })
    assert r.status_code == 400, r.text


def test_an_id_too_big_for_sqlite_is_a_404_not_a_crash(client: TestClient, auth) -> None:
    """超出 int64 的 id：sqlite3 在绑参数那一层抛 OverflowError，不是「查无此行」。

    不接的话，`/api/entries/99999999999999999999` 这种地址（爬虫、手抖、旧链接）
    全都是裸 500。这么大的 id 在这个库里不可能存在，回 404 才是实话。
    """
    huge = 10**20
    for url in (f"/api/entries/{huge}?version=1", f"/api/categories/{huge}", f"/api/memos/{huge}"):
        r = client.patch(url, headers=auth, json={"note": "x"})
        assert r.status_code == 404, (url, r.status_code, r.text)
        assert r.json()["code"] == "not_found"
    assert client.delete(f"/api/entries/{huge}", headers=auth).status_code == 404
    # 外键那一路也一样：payer_id 塞个天文数字
    r = client.post("/api/entries", headers=auth, json={
        "kind": "expense", "date": str(TODAY), "amount_jpy": 100, "payer_id": huge,
    })
    assert r.status_code in (400, 404), r.text


def test_rule_sections_that_are_not_objects_are_refused(client: TestClient, auth) -> None:
    """`weights` / `exact` / `adjustments` 传成数组 —— `.items()` 抛的是裸 500。"""
    for bad in ({"mode": "ratio", "weights": [1, 2, 3]},
                {"mode": "exact", "exact": [100, 200]},
                {"mode": "ratio", "equal_weight": 1, "adjustments": "1:100"}):
        r = client.post("/api/categories", headers=auth,
                        json={"name": f"坏规则{bad['mode']}{len(str(bad))}", "default_rule_json": bad})
        assert r.status_code == 400, (bad, r.status_code, r.text)


def test_clearing_a_not_null_column_is_refused_on_categories_and_memos(
    client: TestClient, auth
) -> None:
    """PATCH 里显式传 null：entries / members 上一轮堵过，这两处漏了。

    不挡就是 NOT NULL 约束在 commit 那一刻炸，冒到顶变成「服务器出错了」，
    人根本不知道是自己哪个字段传空了。
    """
    cid = client.post("/api/categories", headers=auth, json={"name": "可清空"}).json()["id"]
    mid = client.post("/api/memos", headers=auth, json={"title": "备忘"}).json()["id"]
    for url, body in ((f"/api/categories/{cid}", {"icon": None}),
                      (f"/api/categories/{cid}", {"archived": None}),
                      (f"/api/memos/{mid}", {"body": None})):
        r = client.patch(url, headers=auth, json=body)
        assert r.status_code == 400, (url, body, r.status_code, r.text)
        assert r.json()["code"] == "null_field"
        # detail 是要直接插进界面文案的，得是一句话不是数组
        assert isinstance(r.json()["detail"]["fields"], str)
    # 能清空的那两个照旧放行
    assert client.patch(f"/api/categories/{cid}", headers=auth,
                        json={"default_payer_id": None}).status_code == 200


# ------------------------------------------- 配置类字段的长度 / 形状（N22、N23）


def _audit_rows(session: Session) -> int:
    from app.models import AuditLog

    return len(session.exec(select(AuditLog)).all())


def test_member_color_must_be_hex(client: TestClient, auth, session: Session, members) -> None:
    """成员颜色原来什么都收：900KB 的串（之后每次拉成员列表都带着、每次改都整段进审计），
    `url(https://…)` 进了头像的 background，每个人打开 App 都去请求外面的地址"""
    before = _audit_rows(session)
    for bad in ("url(https://x.example/m)", "#" + "a" * 64, "#12345"):
        r = client.patch(f"/api/members/{members[1].id}", headers=auth, json={"color": bad})
        assert r.status_code == 400 and r.json()["code"] == "bad_color", (bad, r.text)
    r = client.post("/api/members", headers=auth,
                    json={"name": "d", "password": "pw123456", "color": "url(https://x)"})
    assert r.status_code == 400 and r.json()["code"] == "bad_color"
    assert _audit_rows(session) == before, "被拒的请求不许留审计"
    assert client.patch(f"/api/members/{members[1].id}", headers=auth,
                        json={"color": "#5c6bc0"}).status_code == 200


def test_category_icon_and_color_are_whitelisted(client: TestClient, auth, session: Session) -> None:
    """`img:https://…` 会被 QIcon 渲染成 <img>，`url(…)` 进 style —— 都是往外发请求的口子"""
    cid = client.post("/api/categories", headers=auth, json={"name": "停车"}).json()["id"]
    before = _audit_rows(session)
    r = client.patch(f"/api/categories/{cid}", headers=auth, json={"icon": "img:https://x.example/p.png"})
    assert r.status_code == 400 and r.json()["code"] == "bad_icon"
    r = client.patch(f"/api/categories/{cid}", headers=auth, json={"color": "url(https://x)"})
    assert r.status_code == 400 and r.json()["code"] == "bad_color"
    r = client.post("/api/categories", headers=auth, json={"name": "外链", "icon": "img:https://x/p.png"})
    assert r.status_code == 400 and r.json()["code"] == "bad_icon"
    r = client.post("/api/categories", headers=auth, json={"name": "外链色", "color": "url(https://x)"})
    assert r.status_code == 400 and r.json()["code"] == "bad_color"
    assert _audit_rows(session) == before
    r = client.patch(f"/api/categories/{cid}", headers=auth,
                     json={"icon": "local_fire_department", "color": "#ef5350"})
    assert r.status_code == 200


def test_text_settings_have_length_and_item_limits(client: TestClient, auth, session: Session) -> None:
    """app_name / backup_path / settlement_methods 原来只验类型：近 1MB 的值照收，
    前后值整段进只增不删的审计，app_name 还进了未登录也能拿的首页和 manifest"""
    from app.settings_spec import SETTINGS_SPEC

    put = lambda key, value: client.put(f"/api/settings/{key}", headers=auth, json={"value": value})  # noqa: E731
    before = _audit_rows(session)
    name_max = SETTINGS_SPEC["app_name"]["max_len"]
    methods = SETTINGS_SPEC["settlement_methods"]
    for key, value, code in (
        ("app_name", "名" * (name_max + 1), "text_too_long"),
        ("backup_path", "/tmp/" + "p" * SETTINGS_SPEC["backup_path"]["max_len"], "text_too_long"),
        ("settlement_methods", ["现金"] * (methods["max_items"] + 1), "too_many_items"),
        ("settlement_methods", ["现金", "长" * (methods["max_len"] + 1)], "text_too_long"),
    ):
        r = put(key, value)
        assert r.status_code == 400 and r.json()["code"] == code, (key, r.text)
    assert _audit_rows(session) == before, "被拒的请求不许留审计"
    assert put("app_name", "我们家").status_code == 200
    assert put("settlement_methods", ["现金", "PayPay"]).status_code == 200


def test_default_rules_padded_with_junk_are_refused(client: TestClient, auth, session: Session) -> None:
    """试算只管规则能不能用，不管多余的键：夹带几百 KB 垃圾的规则原来照存"""
    junk = {"mode": "ratio", "equal_weight": 1, "junk": "x" * 5000}
    cid = client.post("/api/categories", headers=auth, json={"name": "日用"}).json()["id"]
    before = _audit_rows(session)
    r = client.put("/api/settings/default_rule", headers=auth, json={"value": junk})
    assert r.status_code == 400 and r.json()["code"] == "bad_rule"
    r = client.patch(f"/api/categories/{cid}", headers=auth, json={"default_rule_json": junk})
    assert r.status_code == 400 and r.json()["code"] == "bad_rule"
    assert _audit_rows(session) == before
    assert client.put("/api/settings/default_rule", headers=auth,
                      json={"value": {"mode": "ratio", "equal_weight": 1}}).status_code == 200
