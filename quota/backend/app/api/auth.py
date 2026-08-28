import logging

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import EMAIL_DOMAIN_WHITELIST, EMAIL_ENABLED
from app.database import get_db
from app.models import User
from app.schemas import UserRegister, UserLogin, UserOut, TokenOut
from app.services.auth import (
    hash_password, verify_password, create_access_token, get_current_user,
)
from app.services.email_verify import (
    EmailVerifyError, check_rate_limit, domain_allowed, normalize_email,
    store_code, verify_code,
)
from app.services import mailer

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/auth", tags=["认证"])


def _domains_text() -> str:
    return ", ".join("@" + d for d in EMAIL_DOMAIN_WHITELIST)


async def _smtp_send(email: str, code: str) -> None:
    """发送动作异步包装(测试 monkeypatch 点)。"""
    await mailer.send_verification_code(email, code)


@router.get("/email-verify-enabled")
async def email_verify_enabled():
    """前端据此决定注册 Tab 是否渲染邮箱/验证码控件。"""
    return {"enabled": bool(EMAIL_ENABLED)}


@router.post("/send-code")
async def send_code(data: dict):
    """发送注册验证码。时序: 频控检查 -> 落内存 -> 发信 -> (失败则回滚)。"""
    if not EMAIL_ENABLED:
        raise HTTPException(400, "邮件验证功能未启用")
    email = normalize_email(data.get("email", ""))
    if not domain_allowed(email):
        raise HTTPException(400, f"仅支持公司邮箱({_domains_text()})注册")
    remaining = check_rate_limit(email)
    if remaining > 0:
        raise HTTPException(429, f"发送过于频繁, 请 {remaining} 秒后再试")
    code = store_code(email)
    try:
        await _smtp_send(email, code)
    except Exception:
        _store_pop_rollback(email)
        logger.exception("验证码邮件发送失败: %s", email)
        raise HTTPException(502, "验证码邮件发送失败, 请稍后重试; 持续失败请联系管理员")
    from app.config import EMAIL_CODE_TTL_SECONDS
    return {"ok": True, "expires_in": EMAIL_CODE_TTL_SECONDS}


def _store_pop_rollback(email: str) -> None:
    """发送失败回滚: 移除刚存的验证码(仅当条目仍是本次所存)。"""
    from app.services import email_verify as _ev
    _ev._store.pop(normalize_email(email), None)


@router.post("/register", response_model=UserOut)
async def register(data: UserRegister, db: AsyncSession = Depends(get_db)):
    username = (data.username or "").strip()
    if not username:
        raise HTTPException(400, "用户名不能为空")

    email = normalize_email(data.email) if data.email else ""
    if EMAIL_ENABLED:
        if not email:
            raise HTTPException(400, "请填写公司邮箱")
        if not data.code:
            raise HTTPException(400, "请填写邮箱验证码")
        if not domain_allowed(email):
            raise HTTPException(400, f"仅支持公司邮箱({_domains_text()})注册")

    # 用户名唯一
    dup = await db.execute(select(User).where(User.username == username))
    if dup.scalar_one_or_none():
        raise HTTPException(400, "用户名已存在")
    # 用户名不得等于任何已有用户的邮箱(互通登录防撞名)
    dup = await db.execute(select(User).where(User.email == username))
    if dup.scalar_one_or_none():
        raise HTTPException(400, "该用户名与已注册邮箱冲突, 请换一个")
    if email:
        # 邮箱唯一 + 邮箱不得等于任何已有用户的用户名
        dup = await db.execute(select(User).where(User.email == email))
        if dup.scalar_one_or_none():
            raise HTTPException(400, "该邮箱已被使用")
        dup = await db.execute(select(User).where(User.username == email))
        if dup.scalar_one_or_none():
            raise HTTPException(400, "该邮箱已被使用")

    # 验证码校验(功能开启时)
    if EMAIL_ENABLED:
        try:
            verify_code(email, data.code)
        except EmailVerifyError as ex:
            raise HTTPException(ex.status, ex.message)

    user = User(
        username=username,
        hashed_password=hash_password(data.password),
        display_name=data.display_name or username,
        email=email or None,
    )
    db.add(user)
    try:
        await db.commit()
    except Exception:
        await db.rollback()
        raise HTTPException(400, "用户名/邮箱已被使用")
    await db.refresh(user)
    return user


@router.post("/login", response_model=TokenOut)
async def login(data: UserLogin, db: AsyncSession = Depends(get_db)):
    ident = (data.username or "").strip()
    user = None
    if "@" in ident:
        ident_norm = normalize_email(ident)
        # 含 @ 且域名在白名单内 -> 按邮箱查询(互通登录)
        if any(ident_norm.endswith("@" + d) for d in EMAIL_DOMAIN_WHITELIST):
            user = (await db.execute(
                select(User).where(User.email == ident_norm)
            )).scalar_one_or_none()
    if user is None:
        user = (await db.execute(
            select(User).where(User.username == ident)
        )).scalar_one_or_none()
    if not user or not verify_password(data.password, user.hashed_password):
        raise HTTPException(401, "用户名或密码错误")

    token = create_access_token({"sub": str(user.id)})
    return TokenOut(
        access_token=token,
        user=UserOut(id=user.id, username=user.username,
                     display_name=user.display_name, is_admin=user.is_admin),
    )


@router.get("/me", response_model=UserOut)
async def me(user: User = Depends(get_current_user)):
    return user
