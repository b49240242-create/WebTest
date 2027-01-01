"""认证接口（TASK-018）：登录签发 JWT、当前用户、用户管理（管理员）。"""
from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.db import get_db_session
from app.core.exceptions import AppError
from app.core.security import (
    create_access_token,
    get_current_user,
    hash_password,
    verify_password,
)
from app.models import User
from app.schemas.auth import (
    LoginRequest,
    TokenResponse,
    UserCreateRequest,
    UserListResponse,
    UserOut,
)

router = APIRouter(prefix="/auth", tags=["auth"])


def _user_out(user: User) -> UserOut:
    return UserOut(
        id=str(user.id),
        username=user.username,
        display_name=user.display_name,
        email=user.email,
        is_admin=bool(user.is_admin),
        is_active=bool(user.is_active),
    )


def _invalid_credentials() -> AppError:
    return AppError(
        "invalid_credentials",
        "用户名或密码错误。",
        401,
        details={"next_action": "login"},
    )


async def require_admin(current: User = Depends(get_current_user)) -> User:
    """仅管理员可访问的依赖。"""
    if not bool(current.is_admin):
        raise AppError(
            "forbidden_admin",
            "该操作需要管理员权限。",
            403,
            details={"required": "admin", "username": current.username},
        )
    return current


@router.post("/login", response_model=TokenResponse, summary="登录并签发访问令牌（JWT）")
async def login(payload: LoginRequest, session: AsyncSession = Depends(get_db_session)) -> TokenResponse:
    settings = get_settings()
    username = payload.username.strip()
    user = (
        await session.execute(select(User).where(User.username == username))
    ).scalar_one_or_none()

    # 本地开发引导：库中还没有任何用户时，允许用配置的默认管理员账号首次登录并自动创建
    if user is None:
        user_count = int(await session.scalar(select(func.count()).select_from(User)) or 0)
        if (
            user_count == 0
            and username == settings.bootstrap_admin_username
            and payload.password == settings.bootstrap_admin_password
        ):
            user = User(
                username=settings.bootstrap_admin_username,
                display_name="Administrator",
                password_hash=hash_password(payload.password),
                is_admin=True,
                is_active=True,
            )
            session.add(user)
            await session.commit()
            await session.refresh(user)

    if user is None or not bool(user.is_active) or not verify_password(payload.password, user.password_hash):
        raise _invalid_credentials()

    token, expires_in = create_access_token(
        str(user.id), extra={"username": user.username, "is_admin": bool(user.is_admin)}
    )
    return TokenResponse(access_token=token, expires_in=expires_in, user=_user_out(user))


@router.get("/me", response_model=UserOut, summary="当前登录用户")
async def me(current: User = Depends(get_current_user)) -> UserOut:
    return _user_out(current)


@router.post("/users", response_model=UserOut, status_code=201, summary="创建用户（管理员）")
async def create_user(
    payload: UserCreateRequest,
    _admin: User = Depends(require_admin),
    session: AsyncSession = Depends(get_db_session),
) -> UserOut:
    username = payload.username.strip()
    existing = await session.scalar(select(func.count()).select_from(User).where(User.username == username))
    if existing:
        raise AppError(
            "username_exists",
            f"Username {username!r} already exists.",
            409,
            details={"username": username},
        )
    if payload.email:
        email_exists = await session.scalar(
            select(func.count()).select_from(User).where(User.email == payload.email)
        )
        if email_exists:
            raise AppError(
                "email_exists",
                f"Email {payload.email!r} already exists.",
                409,
                details={"email": payload.email},
            )

    user = User(
        username=username,
        display_name=payload.display_name,
        email=payload.email,
        password_hash=hash_password(payload.password),
        is_admin=payload.is_admin,
        is_active=True,
    )
    session.add(user)
    await session.commit()
    await session.refresh(user)
    return _user_out(user)


@router.get("/users", response_model=UserListResponse, summary="用户列表（管理员）")
async def list_users(
    _admin: User = Depends(require_admin),
    session: AsyncSession = Depends(get_db_session),
) -> UserListResponse:
    rows = list((await session.execute(select(User).order_by(User.username.asc()))).scalars())
    return UserListResponse(items=[_user_out(u) for u in rows], total=len(rows))
