from __future__ import annotations

import asyncio
import datetime as dt
import io

from fastapi import APIRouter, Depends, File, Request, Response, UploadFile, status
from sqlmodel import Session, select

from app.auth import MIN_PASSWORD_LEN, current_member, hash_password, verify_password
from app.db import get_session
from app.errors import AppError, not_found, reject_nulls
from app.images import open_image
from app.models import Member, free_color
from app.routers.auth import claim_try, forget, to_member_out
from app.routers.categories import COLOR_RE
from app.schemas import MemberIn, MemberOut
from app.services import audit

#: 成员这张表进审计时不带的字段：密码哈希不该躺在日志里，头像是一坨二进制
_NOT_AUDITED = ("password_hash", "avatar")
#: 登录名、昵称的长度上限。和登录那边（schemas.LoginIn.name）同一条线 ——
#: 不取界面上的 20：命令行（tools.add_member）建的名字可以更长
MAX_NAME = 64

router = APIRouter(prefix="/api/members", tags=["members"])


@router.get("", response_model=list[MemberOut])
def list_members(session: Session = Depends(get_session), me: Member = Depends(current_member)):
    rows = session.exec(select(Member).order_by(Member.display_order, Member.id)).all()
    return [to_member_out(m, viewer=me.id) for m in rows]


@router.post("", response_model=MemberOut, status_code=status.HTTP_201_CREATED)
def create_member(
    body: MemberIn,
    session: Session = Depends(get_session),
    actor: Member = Depends(current_member),
):
    if not body.name:
        raise AppError("name_required", "login name required")
    _check_names(body.name, body.display_name)
    _check_color(body.color)
    # 不给密码建出来的账号**永远登不进来**：密码只能自己改，而他登不进来就改不了，
    # 别人替他改会被上面那条挡下 —— 谁也解不开。建的时候就要有。
    # **排在查重前面**：原来不带密码就能按 409 / 400 把别人的登录名一个个试出来，不建人也不留痕
    # （登录名第五轮起只给本人看）。现在猜错的名字会真建出人、写进审计；猜中的仍只回 409
    if not body.password:
        raise AppError("member_needs_password", "a new member needs an initial password")
    if len(body.password) < MIN_PASSWORD_LEN:
        raise AppError("password_too_short", "password too short", min=MIN_PASSWORD_LEN)
    if session.exec(select(Member).where(Member.name == body.name)).first():
        raise AppError("name_taken", f"login name {body.name} taken", status=409, name=body.name)
    data = body.model_dump(exclude_none=True, exclude={"password"})
    data.setdefault("display_name", body.name)
    # 没挑颜色就发一个**还没人用的**。按人数取模的老做法会撞：
    # 删过人、或者有人自己挑过色之后，新来的很可能拿到一个已经在用的颜色 ——
    # 而头像圆点、账单每人行全靠颜色分辨谁是谁
    data.setdefault("color", free_color(m.color for m in session.exec(select(Member))))
    # 新来的排最后。不给的话是 0，和排第一的那位并列 —— 而排序号也是分摊余数
    # 平局时的依据，并列就只能靠 id 碰运气
    if "display_order" not in data:
        orders = [m.display_order for m in session.exec(select(Member))]
        data["display_order"] = max(orders, default=-1) + 1
    member = Member(**data)
    _check_dates(member.joined_on, member.left_on)
    member.password_hash = hash_password(body.password)   # 空密码上面已经挡掉了
    session.add(member)
    session.flush()
    audit.config(session, actor.id, "create", "member", member.id, None, member, drop=_NOT_AUDITED)
    session.commit()
    session.refresh(member)
    return to_member_out(member)


def _check_names(name: str | None, display_name: str | None) -> None:
    """登录名、昵称：去掉两头空格之后（schemas.MemberIn 里去的）不许空、不许超长。None ＝ 这次没给。

    原来只有界面上卡着（20 字、去空格、不许空），接口照单全收：65 字的登录名建得出来，
    却永远登不上（登录那边限 64）；空昵称让这个人在账单上只剩一个没字的色圆。
    """
    for value in (name, display_name):
        if value is None:
            continue
        if not value:
            raise AppError("name_required", "name required")
        if len(value) > MAX_NAME:
            raise AppError("text_too_long", f"name longer than {MAX_NAME}", limit=MAX_NAME)


def _check_color(color: str | None) -> None:
    """成员颜色只许 #rrggbb（和分类同一条，见 categories.COLOR_RE）。None ＝ 这次没给。

    原来什么都收：900KB 的字符串能存进去（之后每次拉成员列表都带着、每次改都整段进审计），
    `url(https://…)` 会进头像的 background，每个人打开 App 都去请求外面的地址。界面上只能从色板挑
    """
    if color is not None and not COLOR_RE.fullmatch(color):
        raise AppError("bad_color", "color must be #rrggbb", field="color")


def _check_dates(joined: dt.date, left: dt.date | None) -> None:
    """搬走日不能早于入住日。

    早了的话这个人**哪一天都不在籍**：之后每笔账都没有他的份，而成员列表里
    他还在、也看不出哪里不对。搬走日和入住日同一天可以（住了一天）。
    """
    if left is not None and left < joined:
        raise AppError(
            "member_dates_invalid", "left_on before joined_on",
            joined=joined.isoformat(), left=left.isoformat(),
        )


@router.patch("/{member_id}", response_model=MemberOut)
def update_member(
    member_id: int,
    body: MemberIn,
    request: Request,
    session: Session = Depends(get_session),
    me: Member = Depends(current_member),
):
    member = session.get(Member, member_id)
    if member is None:
        raise not_found("member")

    # **登录名和密码只能改自己的。** 这屋里三个人是互相信任的，但「信任」不该等于
    # 「谁都能把别人锁在门外」—— 这两样都是**没法自己恢复**的动作：
    # 实测把别人的 name 改掉，他用自己的用户名登录直接 401，而且毫无自救手段。
    #
    # **joined_on / left_on 故意不在此列。** 它们看着也危险（一改那个人就进出
    # 分摊名单），但那是**家务动作不是自助动作**：人搬走之后多半不会再打开这个 app，
    # 只许本人改的话谁也标不掉他，从此每笔账都照样算他一份 —— 比要防的问题更糟。
    # 昵称、颜色、语言、排序同理：改错了当事人自己看得见、也改得回来。
    private = ["name"] if "name" in body.model_fields_set and body.name is not None else []
    if body.password is not None:
        private.append("password")
    if private and member.id != me.id:
        raise AppError(
            "forbidden_self_only", f"self only: {private}", status=403, fields=", ".join(private)
        )
    if body.password is not None and len(body.password) < MIN_PASSWORD_LEN:
        raise AppError("password_too_short", "password too short", min=MIN_PASSWORD_LEN)
    renaming = body.name is not None and body.name != member.name
    if (body.password is not None or renaming) and member.password_hash:
        # 已经设过密码的，得先报出旧的。手机搁桌上没锁屏，别人顺手就能改掉。
        # 改登录名同理：名字被人换了，本人一样登不进来。原样发回来的不算改
        # **和登录一样节流**：不节流的话，拿到 token 的人（局域网 http 下它是明文）
        # 可以对着这里无限猜旧密码，猜中就改掉、把本人锁在门外
        key = (request.client.host if request.client else "?", f"pw:{member.id}")
        claim_try(key)
        if not verify_password(body.old_password or "", member.password_hash):
            raise AppError("wrong_password", "current password does not match", status=403)
        forget(key)

    # exclude_unset 而不是 exclude_none：PATCH 的语义是「我发了什么就改什么」。
    # 用 exclude_none 的话 left_on 一旦填错就再也清不掉 —— null 会被当成「没发」，
    # 于是那个人永远是「已退出」，回不来
    fields = body.model_dump(exclude_unset=True, exclude={"password", "old_password"})
    # 显式传 null 的那几个：数据库上是 NOT NULL，直接 setattr 下去就是 500。
    # left_on 不在里面 —— 它**必须**清得掉，否则填错一次那个人就永远是「已退出」
    reject_nulls(fields, ("name", "display_name", "color", "display_order", "joined_on", "lang", "away"))
    _check_names(fields.get("name"), fields.get("display_name"))
    _check_color(fields.get("color"))
    if "name" in fields:
        clash = session.exec(select(Member).where(Member.name == fields["name"])).first()
        if clash is not None and clash.id != member_id:
            # 这一条原来会撞穿到数据库的唯一约束，返回 500；POST 那边早就是 409 了
            raise AppError("name_taken", "login name taken", status=409, name=fields["name"])
    # 先验再改：改到一半抛出去的话，这个 session 里的 member 已经是脏的
    _check_dates(fields.get("joined_on", member.joined_on), fields.get("left_on", member.left_on))
    before = member.model_copy()
    for key, value in fields.items():
        setattr(member, key, value)
    if body.password:
        member.password_hash = hash_password(body.password)
    session.add(member)
    after = member.model_copy()
    audit.config(session, me.id, "update", "member", member.id, before, after, drop=_NOT_AUDITED)
    if body.password:
        # 改密码只记「改了」，不记任何和密码有关的值
        audit.config(session, me.id, "password", "member", member.id, None, {"password_changed": True})
    session.commit()
    session.refresh(member)
    return to_member_out(member, viewer=me.id)


#: 头像上传上限。照片在前端就裁方缩小了（src/shrinkImage.ts），传上来的只有十几 KB；
#: 1MB 是留给 curl 和没更新的旧页面的。挡在读之前 —— 不能先读进内存再判断
MAX_AVATAR_BYTES = 1 * 1024 * 1024
#: 存下来的边长。界面上最大只用到 40px，三倍屏也就 120px，192 足够清楚了
AVATAR_SIZE = 192


def _compress_avatar(raw: bytes) -> bytes:
    """把上传的图片压成一张小方图。

    前端已经裁方缩小过一遍，这里**照样再做一遍**：传上来的字节不可信，
    重新解码、重新编码才能保证存下去的一定是一张干净的小 WebP。
    好在已经是小图了，这一下是毫秒级的活。

    做四件事，缺一不可：
      * **按 EXIF 摆正** —— 手机横过来拍的照片，不转的话头像是躺着的
      * **居中裁成正方形** —— 头像是个圆，直接缩放会把人脸压扁
      * 转成 WebP —— 同画质下比 JPEG 小三成左右
      * 丢掉所有元数据 —— EXIF 里有拍摄地点的 GPS
    """
    from PIL import Image, ImageOps   # 用到才载：Pillow 常驻要 6MB，而换头像一年没几次

    try:
        img = ImageOps.fit(open_image(raw), (AVATAR_SIZE, AVATAR_SIZE), method=Image.Resampling.LANCZOS)
        img = img.convert("RGB")
    except Exception as e:  # Pillow 认不出的、或者解压炸弹
        raise AppError("avatar_not_image", "not an image") from e
    buf = io.BytesIO()
    img.save(buf, "WEBP", quality=80, method=6)
    return buf.getvalue()


@router.post("/{member_id}/avatar", response_model=MemberOut)
async def upload_avatar(
    member_id: int,
    file: UploadFile = File(...),
    session: Session = Depends(get_session),
    me: Member = Depends(current_member),
):
    """换头像。只能换自己的。"""
    member = session.get(Member, member_id)
    if member is None:
        raise not_found("member")
    if member.id != me.id:
        raise AppError("forbidden_self_only", "avatar is self only", status=403, fields="avatar")

    # 多读一个字节：正好等于上限的放过，超一点就拒 —— 不先整个读进内存
    raw = await file.read(MAX_AVATAR_BYTES + 1)
    if len(raw) > MAX_AVATAR_BYTES:
        raise AppError(
            "avatar_too_big", "avatar over the size limit", status=413,
            limit_mb=MAX_AVATAR_BYTES // 1024 // 1024,
        )
    if not raw:
        raise AppError("avatar_empty", "no file received")

    member.avatar = await asyncio.to_thread(_compress_avatar, raw)
    member.avatar_version += 1
    session.add(member)
    session.commit()
    session.refresh(member)
    return to_member_out(member)


@router.get("/{member_id}/avatar")
def get_avatar(
    member_id: int,
    session: Session = Depends(get_session),
    _: Member = Depends(current_member),
) -> Response:
    """头像图片。成员列表里只带它的地址（`?v=版本号`），图在这儿单取。

    **可以缓存一年**：换头像版本号就加一、地址跟着变，浏览器手里那张旧的
    不会再被用到 —— 所以别人换了头像，这边下一次拉成员列表（冷启动、切回前台）
    就会换上新的；没换的时候一张图都不重下。
    原来头像是 base64 塞在成员列表里的，每次切回前台都把三个人的头像整个重传一遍。

    要登录：`<img>` 带不了 token，前端是 fetch 下来再给 img 的（src/avatars.ts）。
    """
    member = session.get(Member, member_id)
    if member is None or not member.avatar:
        raise not_found("avatar")
    return Response(
        content=member.avatar,
        media_type="image/webp",
        headers={"Cache-Control": "private, max-age=31536000, immutable"},
    )


@router.delete("/{member_id}/avatar", response_model=MemberOut)
def delete_avatar(
    member_id: int,
    session: Session = Depends(get_session),
    me: Member = Depends(current_member),
):
    """撤掉头像，回到那个带首字的色圆。"""
    member = session.get(Member, member_id)
    if member is None:
        raise not_found("member")
    if member.id != me.id:
        raise AppError("forbidden_self_only", "avatar is self only", status=403, fields="avatar")
    member.avatar = None
    member.avatar_version += 1
    session.add(member)
    session.commit()
    session.refresh(member)
    return to_member_out(member)
