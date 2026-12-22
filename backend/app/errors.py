"""路由层的错误。

后端只返数据和枚举 key，**不返界面文案** —— 这条规矩写在 main.py 和 schemas.py
的开头，业务错那一路（LedgerError / BillError / RuleError / SplitError）一直守着。
漏的是路由这一路：`HTTPException(404, "账目不存在")` 返出去的是
`{detail: "一句中文"}`，没有 code，前端只能把那句话原样贴到界面上 ——
于是日文界面上会冒出中文。

码是按「**用户看到之后该做什么**」分的，不是按「哪个函数抛的」分的：
「账目不存在 / 账单不存在 / 备忘不存在」对用户是同一件事（刷新一下再试），
就共用一个 `not_found`，具体是什么放进 detail 给排查用。
一个错一个码的话，十几条文案说的是同一句话，翻译两遍还容易翻歪。
"""

from __future__ import annotations

from typing import Any

from fastapi.responses import JSONResponse


class AppError(ValueError):
    def __init__(self, code: str, message: str, *, status: int = 400, **detail: Any) -> None:
        super().__init__(message)
        self.code = code
        self.status = status
        self.detail = detail


def reject_nulls(fields: dict[str, Any], names: tuple[str, ...]) -> None:
    """PATCH 里把非空字段显式传成 null 的，在这里挡掉。

    不挡的话是**裸 500**：NOT NULL 约束要等到 commit 才炸，那时已经是
    IntegrityError 冒到最外层。前端拿到的是「服务器出错了」，人不知道自己哪里填错了。

    `fields` 拼成一句话再进 detail —— 这个值是要直接插进界面文案的 `{fields}` 的，
    传数组的话 vue-i18n 会把 `["a","b"]` 原样印进 toast。
    """
    nulled = [k for k in names if k in fields and fields[k] is None]
    if nulled:
        raise AppError("null_field", f"cannot be cleared: {nulled}", fields=", ".join(nulled))


def refuse_stale(was: str | None, now: str, new: str) -> None:
    """备忘那几格：手里的字是从 `was` 改起的，库里却已经不是它了 —— 别人这期间改过，不许盖。

    带上现在的样子，前端把两份摆出来由人选。正好和要写的一样就放行：
    上一次其实存上了、只是回话丢在路上。没带 `was` 的照旧直接写。
    """
    if was is not None and now not in (was, new):
        raise AppError("text_changed", "changed by someone else meanwhile", status=409, now=now)


def not_found(what: str) -> AppError:
    """找不到了。多半是别人刚删掉、或者手里这份列表旧了 —— 刷新一下再试。"""
    return AppError("not_found", f"{what} not found", status=404, what=what)


#: 这些错误是「用户输入不对」，不是 500。个别要用 409 让前端知道该刷新
#: （bill_changed：刚有人出过账；amount_jump：不是刷新，是请人确认一次再带标志重发）。
CONFLICT_CODES = {"version_conflict", "transfer_changed", "bill_changed", "amount_jump"}


def error_response(exc: Any) -> JSONResponse:
    """业务错误 → `{code, message, detail}`。

    exc 是 main.py 注册的那六族之一（都带 code / detail）。参数不写成那几个类：
    那样 errors.py 就得反过来 import services —— 它是 auth、中间件、路由共用的底层模块，
    不该依赖业务层。
    """
    # AppError 自己带状态码（404/403/409 都有），别的那几种统一 400，
    # 只有 CONFLICT_CODES 那几个要 409 —— 前端靠它知道该刷新再重试（或者问人一句）
    status_code = getattr(exc, "status", None) or (409 if exc.code in CONFLICT_CODES else 400)
    return JSONResponse(
        status_code=status_code,
        content={"code": exc.code, "message": str(exc), "detail": exc.detail},
    )
