from __future__ import annotations

import os
import shlex
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Depends
from sqlmodel import Session

from app.auth import current_member
from app.core.rules import RuleError
from app.core.split import SplitError, try_default_rule
from app.db import get_session
from app.errors import AppError, not_found
from app.models import Category, Member, today_jst
from app.schemas import SettingIn, SettingOut
from app.services import audit
from app.services import ledger as ledger_svc
from app.services import settings as settings_svc
from app.services.backup import BASE_DIR, backup_dir
from app.services.backup import resolve_backup_path as backup_dir_for
from app.settings_spec import SETTINGS_SPEC

router = APIRouter(prefix="/api/settings", tags=["settings"])

#: 前端产物所在的整个前端目录（app/spa.py 里 DIST 的上两级）。备份不许落在这下面
WEB_ROOT = (Path(__file__).resolve().parents[3] / "frontend").resolve()


def _bad(key: str, want: str) -> AppError:
    """这一项的值不对。**一个码就够**：用户正看着那一格，界面上说
    「「余数归谁」这个设置的值不对」他就知道是哪儿了 —— 为十来种类型各造一个码，
    翻出来的十几句话说的是同一件事，还容易翻歪。具体想要什么放 detail 里给排查用。"""
    return AppError("setting_invalid", f"{key} wants {want}", key=key, want=want)


def _out(key: str, value: Any) -> SettingOut:
    spec = SETTINGS_SPEC[key]
    return SettingOut(
        key=key, value=value, type=spec["type"], hidden=bool(spec.get("hidden")), group=spec["group"],
        note_zh=spec["note_zh"], note_ja=spec["note_ja"],
        help_zh=spec.get("help_zh"), help_ja=spec.get("help_ja"),
        options=spec.get("options"), min=spec.get("min"), max=spec.get("max"),
    )


def _backup_path_locked(session: Session, value: str) -> bool:
    """备份目录在网页上只许留在 backend/backups 里（或者原样存回现在这个）。

    服务多半是 root 跑的：放开的话，拿到任何一张 token 的人都能让它往机器上任意位置
    建目录、写整本账的明文。指到外接盘、NAS 本来就要在服务器上先挂好盘，
    顺手跑一句 tools.backup_dir 就行，那边还会当场试写"""
    target = backup_dir_for(value)
    home = (BASE_DIR / "backups").resolve()
    if target.is_relative_to(home):
        return False
    try:
        return target != backup_dir(session)
    except ValueError:            # 现在存着的是一条解析不了的坏路径
        return True


@router.get("", response_model=list[SettingOut])
def list_settings(session: Session = Depends(get_session), _: Member = Depends(current_member)):
    """连同 type / 取值范围 / 中日文说明一起给出去，面板照着渲染就行。"""
    # 一次取全：原来每一项各 get 一次，十几条设置就是十几个来回（每次开 App 都调）。
    # 没存过的那项用默认值 —— 和 settings_svc.get 同一个口径
    stored = {row.key: row.value_json for row in settings_svc.all_settings(session)}
    return [_out(key, stored[key] if key in stored else spec["default"])
            for key, spec in SETTINGS_SPEC.items()]


@router.put("/{key}", response_model=SettingOut)
def update_setting(
    key: str,
    body: SettingIn,
    session: Session = Depends(get_session),
    me: Member = Depends(current_member),
):
    if key not in SETTINGS_SPEC:
        raise not_found("setting")
    spec = SETTINGS_SPEC[key]
    value = body.value

    # 引用类的两项要查存在性。原来 member_id_or_null **一个分支都没匹配上**，
    # 直接穿过整条 if/elif 落库：实测 "不是数字" / {"a":1} / [1,2,3] / 3.14 / 99999 全收。
    # 存进去之后固定费面板拿它当兜底垫付人，记账当场 400 unknown_member，
    # 而报错指向的是账目、不是这条设置 —— 人被卡在「记不了账」且找不到原因。
    # 同一个文件里 json 类型的设置是「当场试着用一下」的，这一层照做
    if spec["type"] == "member_id_or_null" or key.endswith("_category_id"):
        model = Member if spec["type"] == "member_id_or_null" else Category
        if value is not None:
            if not isinstance(value, int) or isinstance(value, bool):
                raise _bad(key, "id")
            target = session.get(model, value)
            if target is None:
                raise AppError("not_found", f"{key} points nowhere", what="setting_ref", key=key)
            # 兜底分类只能是**还在用的日常分类**。界面上那个下拉本来就只列日常的，接口原来不查：
            # 指到房租的话，日常支出落进固定费 —— 出账时日期被盖成出账日，固定费面板上
            # 平白多出一笔「另有 N 笔」；指到归档的，记账那屏连这个分类都看不到
            if isinstance(target, Category) and (target.archived or target.monthly):
                raise _bad(key, "daily category")
    elif spec["type"] == "str" and not isinstance(value, str):
        raise _bad(key, "str")
    elif key == "backup_path":
        # 备份是整本账的明文（含密码哈希）。**不许指进前端产物目录** ——
        # 那个目录整个对外发，未登录就能下载。NUL 字符会让后面建目录时直接 500
        if "\x00" in value:
            raise _bad(key, "path")
        try:
            target = backup_dir_for(value)
        except ValueError:
            raise _bad(key, "path") from None
        if target == WEB_ROOT or target.is_relative_to(WEB_ROOT):
            raise _bad(key, "outside web root")
    elif spec["type"] in {"int", "int_or_null"}:
        if value is not None:
            if not isinstance(value, int) or isinstance(value, bool):
                raise _bad(key, "int")
            lo, hi = spec.get("min"), spec.get("max")
            if (lo is not None and value < lo) or (hi is not None and value > hi):
                # 越界单独一个码：这是面板上**唯一碰得到**的一种（数字框），
                # 而「要在 0〜90 之间」正是这一条里唯一有用的信息 ——
                # 归进 setting_invalid 的话说出来的只剩「值不对」
                raise AppError(
                    "setting_out_of_range", f"{key} must be {lo}..{hi}",
                    key=key, min=lo, max=hi,
                )
        elif spec["type"] == "int":
            raise _bad(key, "required")
    elif spec["type"] == "enum" and value not in spec["options"]:
        raise _bad(key, str(spec["options"]))
    elif spec["type"] == "bool" and not isinstance(value, bool):
        raise _bad(key, "true/false")
    elif spec["type"] == "string_list" and not (
        isinstance(value, list) and all(isinstance(v, str) for v in value)
    ):
        raise _bad(key, "list")
    elif spec["type"] == "json":
        # **当场试着用一下**（每笔账的兜底分摊规则，怎么试见 try_default_rule）
        if not isinstance(value, dict):
            raise _bad(key, "object")
        try:
            try_default_rule(value, [m.id for m in ledger_svc.active_members(session, today_jst())])
        except (RuleError, SplitError) as e:
            raise AppError("bad_rule", f"{key} rule unusable: {e}", key=key, why=e.code) from e

    # 长度、条数上限（spec 里的 max_len / max_items）。原来只验类型：一个请求就能把近 1MB 的字符串
    # 存进去，前后值还整段写进只增不删的审计
    max_len, max_items = spec.get("max_len"), spec.get("max_items")
    if max_items is not None and isinstance(value, list) and len(value) > max_items:
        # 条数超限单独一个码：借 text_too_long 的话界面会说「字太多了」，照着删字解决不了
        raise AppError("too_many_items", f"{key} has too many items", key=key, limit=max_items)
    texts = value if isinstance(value, list) else [value] if isinstance(value, str) else []
    if max_len is not None and any(len(v) > max_len for v in texts):
        raise AppError("text_too_long", f"{key} too long", key=key, limit=max_len)

    if key == "backup_path" and _backup_path_locked(session, value):
        # 给一句能整行拷去跑的命令
        prefix = "docker compose exec nagaya " if os.getenv("NAGAYA_CONTAINER") == "1" else f"cd {BASE_DIR} && "
        raise AppError(
            "backup_path_locked", "backup_path can only be moved from the server", status=403,
            command=f"{prefix}.venv/bin/python -m tools.backup_dir {shlex.quote(value)}",
        )

    # 留痕：余数归谁、兜底规则、默认垫付人这些一改，之后每一笔都换一种分法。
    # set_ 自己 commit，审计那一行跟着它一起进库
    audit.config(
        session, me.id, "update", "setting", None,
        {"key": key, "value": settings_svc.get(session, key)}, {"key": key, "value": value},
    )
    settings_svc.set_(session, key, value)
    return _out(key, value)
