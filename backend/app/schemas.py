"""API 的出入参。后端只返数据和枚举 key，**不返界面文案**（文案全在前端 vue-i18n）。"""

from __future__ import annotations

import datetime as dt
from typing import Annotated, Any, Optional

from pydantic import Field, field_validator
from sqlmodel import SQLModel

from app.models import EntryKind, Lang

#: 排序号的范围。不设的话一条 display_order=2^63-1 的备忘会让之后
#: 「新建」算下一个序号时溢出 SQLite 的整数 —— 翻成一个误导人的 404
OrderNo = Annotated[int, Field(ge=-1_000_000, le=1_000_000)]


def _no_bool_amount(v: Any) -> Any:
    """`amount_jpy: true` 会被 Pydantic 悄悄转成 1，入库成 ¥1。

    服务层那句 `isinstance(amount, bool)` 挡不住它 —— 等它到服务层时已经是 int 了。
    要挡只能挡在转换之前。
    """
    if isinstance(v, bool):
        raise ValueError("金额不能是 true/false")
    return v


class LoginIn(SQLModel):
    # 限长：不限的话，有人拿一串串 1MB 的名字刷登录，节流表会把每一个都存下来，
    # 一分钟就能把进程的内存撑爆（审计实测 60 次请求常驻 97MB）
    name: str = Field(max_length=64)
    password: str = Field(max_length=256)


class MemberOut(SQLModel):
    id: int
    name: str
    display_name: str
    color: str
    display_order: int
    joined_on: dt.date
    left_on: Optional[dt.date]
    lang: Lang
    is_active: bool
    #: 头像的地址 `/api/members/{id}/avatar?v={版本}`，没设过是 null。
    #: 图不跟着成员走：原来是整张 base64 塞在这儿，每次拉成员列表都重传一遍。
    #: 现在列表只带地址，图单取、按地址长缓存（版本号一变地址就变）。
    #: 那个端点照样要登录 —— 前端 fetch 下来给 <img>，不开公开的口子
    avatar: Optional[str] = None
    avatar_version: int = 0
    #: 离家模式（见 models.Member.away）
    away: bool = False


class LoginOut(SQLModel):
    token: str
    member: MemberOut


class MemberIn(SQLModel):
    name: Optional[str] = None
    display_name: Optional[str] = None
    color: Optional[str] = None
    display_order: Optional[OrderNo] = None
    joined_on: Optional[dt.date] = None
    left_on: Optional[dt.date] = None
    lang: Optional[Lang] = None
    #: 离家模式。和入住/搬走日一样谁都能切：人在老家多半不会自己打开 app 去开
    away: Optional[bool] = None
    password: Optional[str] = None
    #: 改自己的密码、登录名时要先验一遍旧的。手机放桌上被人顺手改掉，自己就进不来了
    old_password: Optional[str] = None

    @field_validator("name", "display_name")
    @classmethod
    def _strip(cls, v: Optional[str]) -> Optional[str]:
        """两头的空格去掉。界面上一直是去掉了再发的，接口这边原来照收：
        建出一个叫「 ren 」的账号，登录时打 ren 永远是 401。长度和空串在路由里查（要出码）"""
        return v.strip() if isinstance(v, str) else v


class CategoryIn(SQLModel):
    name: Optional[str] = None
    icon: Optional[str] = None
    color: Optional[str] = None
    default_rule_json: Optional[dict[str, Any]] = None
    monthly: Optional[bool] = None
    display_order: Optional[OrderNo] = None
    archived: Optional[bool] = None
    note: Optional[str] = None
    default_payer_id: Optional[int] = None
    same_as_last: Optional[bool] = None


class CategoryPatch(CategoryIn):
    #: 备注是从哪句改起的（errors.refuse_stale）
    was: Optional[str] = None


class CategoryOut(SQLModel):
    id: int
    name: str
    icon: str
    color: str
    default_rule_json: Optional[dict[str, Any]]
    monthly: bool
    display_order: int
    archived: bool
    note: str
    default_payer_id: Optional[int]
    same_as_last: bool


class MemoIn(SQLModel):
    title: Optional[str] = None
    body: Optional[str] = None
    display_order: Optional[OrderNo] = None


class MemoPatch(MemoIn):
    #: 这一格（一次只改名字或者内容）是从哪句改起的（errors.refuse_stale）
    was: Optional[str] = None


class MemoOut(SQLModel):
    id: int
    title: str
    body: str
    display_order: int
    updated_at: dt.datetime


class EntryIn(SQLModel):
    kind: EntryKind = EntryKind.expense
    date: dt.date
    amount_jpy: int
    payer_id: int
    title: str = ""
    note: str = ""
    category_id: Optional[int] = None
    to_member_id: Optional[int] = None
    member_ids: Optional[list[int]] = None
    rule: Optional[dict[str, Any]] = None
    #: 幂等键（见 models.RequestKey）。同一个键只记一次，不落在 entry 上
    client_key: Optional[str] = Field(default=None, min_length=8, max_length=64)
    #: 固定费金额和上一期差了好几倍（409 amount_jump）之后，人看过、点了「确定」再重发时带 true
    confirm_jump: Optional[bool] = None

    _amount_not_bool = field_validator("amount_jpy", mode="before")(_no_bool_amount)


class EntryPatch(SQLModel):
    """改一笔账。**每个字段都可选** —— 没传的就不动。

    这不是洁癖：原来 PATCH 复用 EntryIn（payer_id 是必填），于是固定费面板改个金额
    也被迫带上 payer_id，而那一屏根本没显示过付款人。结果是 Kan 垫的电费被 Go 改一下
    金额就算到了 Go 头上，两人余额各错一个电费钱，零提示。
    """

    kind: Optional[EntryKind] = None
    date: Optional[dt.date] = None
    amount_jpy: Optional[int] = None
    payer_id: Optional[int] = None
    title: Optional[str] = None
    note: Optional[str] = None
    category_id: Optional[int] = None
    to_member_id: Optional[int] = None
    member_ids: Optional[list[int]] = None
    rule: Optional[dict[str, Any]] = None
    #: 同 EntryIn.confirm_jump。只改分摊、垫付人，金额没动的不会被问
    confirm_jump: Optional[bool] = None

    _amount_not_bool = field_validator("amount_jpy", mode="before")(_no_bool_amount)


class EntryOut(SQLModel):
    id: int
    kind: EntryKind
    date: dt.date
    title: str
    amount_jpy: int
    category_id: Optional[int]
    payer_id: int
    to_member_id: Optional[int]
    statement_id: Optional[int]
    statement_label: Optional[str]
    #: 所属那张账单的出账时刻。老账单的 label 是空的（名字由前端按出账日渲染），
    #: 只给 label 的话编辑页那条「这笔已经出过账」的提示永远拼不出来
    statement_cut_at: Optional[dt.datetime] = None
    split_rule_json: dict[str, Any]
    note: str
    created_by: Optional[int]
    created_at: dt.datetime
    updated_at: dt.datetime
    version: int
    #: 「逐笔轮转」时这一笔的轮转种子（Entry.rotation，没存的已经换成序号）。编辑页的预览照它算
    rotate_seed: int
    #: 分摊快照 {member_id: 日元}。**这才是钱的真相**，规则只是为了还原界面
    shares: dict[str, int]


class EntryChange(SQLModel):
    field: str
    #: shares 是 {member_id: 日元}，只含变了的人；其余是那个字段原来 / 现在的值
    before: Any = None
    after: Any = None


class EntryHistoryItem(SQLModel):
    at: dt.datetime
    member_id: Optional[int]
    action: str
    changes: list[EntryChange]


class StatementOut(SQLModel):
    id: int
    label: str
    cut_at: dt.datetime
    covers_from: Optional[dt.date]
    covers_to: Optional[dt.date]
    cut_by: Optional[int]
    #: 列表页要在每一行上直接显示金额和结清状态，不然得为每张单子再拉一次账单接口。
    #: 金额取**实时**值（出账后改过就显示改后的），跟详情页对得上。
    total_expense: int = 0
    settled: bool = False


class BalancesOut(SQLModel):
    #: {member_id: 余额}。正数＝别人欠他，负数＝他欠别人。合计恒为 0
    balances: dict[str, int]


class SettingOut(SQLModel):
    key: str
    value: Any
    type: str
    #: 通用面板里不渲染它 —— 有专门的卡片管（比如 App 名字和图标）。
    #: 仍然照常返回：那张卡片要读它的值
    hidden: bool = False
    #: 设置页放哪一组：entry / split / check / backup
    group: str
    note_zh: str
    note_ja: str
    #: 一句话讲不完的，点「更多」才展开
    help_zh: Optional[str] = None
    help_ja: Optional[str] = None
    options: Optional[list[Any]] = None
    min: Optional[int] = None
    max: Optional[int] = None


class ConfirmIn(SQLModel):
    """账单上点「确认已完成」。expect_left 是打开对话框那一刻看到的「还差多少」"""

    statement_id: Optional[int] = None
    from_id: int
    to_id: int
    amount: int
    expect_left: int
    date: Optional[dt.date] = None

    # true 会被当成 1：「确认已完成」就记成一笔 ¥1 的转账
    _amount_not_bool = field_validator("amount", "expect_left", mode="before")(_no_bool_amount)


class ReviewAckIn(SQLModel):
    """「待核对」里的一条点了「没问题」。key 是账单上那一条自带的"""

    key: str


class CarryIn(SQLModel):
    """点「按上期记上」。category_ids 是按钮上列出来的那几项；**不给就什么都不记**
    （旧版前端打开账单页就不带 body 调一次，见 routers/bill.carry_monthly）"""

    category_ids: Optional[list[int]] = None
    #: 点的那一刻手机上看到的「最近一张账单」的 id（没出过账给 0）。和服务器上的对不上
    #: ＝ 刚有人出过账，这一下会把房租记进**下一期**，于是 409 bill_changed、什么都不记。
    #: 不带就不核（旧版前端）
    after_statement_id: Optional[int] = None


class SettingIn(SQLModel):
    value: Any
