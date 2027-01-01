"""认证安全原语（TASK-018）：口令哈希（PBKDF2-SHA256）与 HS256 JWT 编解码（仅标准库）。"""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import time
import uuid

from fastapi import Depends, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.db import get_db_session
from app.core.exceptions import AppError
from app.models import User

_PBKDF2_ITERATIONS = 120_000
_bearer_scheme = HTTPBearer(auto_error=False, description="Bearer <access_token>")


def _b64url_encode(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _b64url_decode(text: str) -> bytes:
    padding = "=" * (-len(text) % 4)
    return base64.urlsafe_b64decode(text + padding)


# ---------------------------------------------------------------------------
# 口令哈希
# ---------------------------------------------------------------------------


def hash_password(password: str) -> str:
    """生成口令哈希：`pbkdf2_sha256$<iterations>$<salt_b64>$<dk_b64>`。"""
    salt = os.urandom(16)
    derived = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, _PBKDF2_ITERATIONS)
    return f"pbkdf2_sha256${_PBKDF2_ITERATIONS}${_b64url_encode(salt)}${_b64url_encode(derived)}"


def verify_password(password: str, stored_hash: str | None) -> bool:
    """常量时间比较校验口令；哈希格式非法一律返回 False。"""
    if not stored_hash:
        return False
    try:
        algorithm, iterations_text, salt_text, dk_text = stored_hash.split("$", 3)
        if algorithm != "pbkdf2_sha256":
            return False
        iterations = int(iterations_text)
        salt = _b64url_decode(salt_text)
        expected = _b64url_decode(dk_text)
    except (ValueError, TypeError):
        return False
    derived = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, iterations)
    return hmac.compare_digest(derived, expected)


# ---------------------------------------------------------------------------
# JWT（HS256，标准库实现）
# ---------------------------------------------------------------------------


def create_access_token(subject: str, *, extra: dict | None = None, expires_minutes: int | None = None) -> tuple[str, int]:
    """签发访问令牌，返回 (token, expires_in_seconds)。"""
    settings = get_settings()
    expire_minutes = expires_minutes if expires_minutes is not None else settings.jwt_expire_minutes
    now = int(time.time())
    payload: dict = {"sub": subject, "iat": now, "exp": now + expire_minutes * 60}
    if extra:
        payload.update(extra)
    header = {"alg": settings.jwt_algorithm, "typ": "JWT"}
    header_part = _b64url_encode(json.dumps(header, separators=(",", ":")).encode("utf-8"))
    payload_part = _b64url_encode(json.dumps(payload, separators=(",", ":")).encode("utf-8"))
    signing_input = f"{header_part}.{payload_part}".encode("ascii")
    signature = hmac.new(settings.jwt_secret.encode("utf-8"), signing_input, hashlib.sha256).digest()
    token = f"{header_part}.{payload_part}.{_b64url_encode(signature)}"
    return token, expire_minutes * 60


def decode_access_token(token: str) -> dict:
    """校验并解析访问令牌；失败统一抛 401 invalid_token。"""
    settings = get_settings()

    def _invalid(reason: str) -> AppError:
        return AppError(
            "invalid_token",
            f"登录凭据无效或已过期（{reason}），请重新登录。",
            401,
            details={"reason": reason, "next_action": "login"},
        )

    try:
        header_part, payload_part, signature_part = token.split(".")
        header = json.loads(_b64url_decode(header_part))
        payload = json.loads(_b64url_decode(payload_part))
        signature = _b64url_decode(signature_part)
    except Exception as exc:  # noqa: BLE001 - 任何解析错误均为无效令牌
        raise _invalid("malformed") from exc

    if header.get("alg") != settings.jwt_algorithm:
        raise _invalid("unsupported_alg")

    expected = hmac.new(
        settings.jwt_secret.encode("utf-8"),
        f"{header_part}.{payload_part}".encode("ascii"),
        hashlib.sha256,
    ).digest()
    if not hmac.compare_digest(expected, signature):
        raise _invalid("bad_signature")

    exp = payload.get("exp")
    if not isinstance(exp, (int, float)) or exp < time.time():
        raise _invalid("expired")
    if not payload.get("sub"):
        raise _invalid("missing_subject")
    return payload


# ---------------------------------------------------------------------------
# FastAPI 依赖
# ---------------------------------------------------------------------------


def _unauthorized(message: str) -> AppError:
    return AppError(
        "not_authenticated",
        message,
        401,
        details={"next_action": "login"},
    )


async def get_current_user(
    request: Request,
    credentials: HTTPAuthorizationCredentials | None = Depends(_bearer_scheme),
    session: AsyncSession = Depends(get_db_session),
) -> User:
    """解析请求身份：优先 Authorization: Bearer <token>；SSE 场景允许 ?access_token=<token>。"""
    token: str | None = None
    if credentials is not None and credentials.scheme.lower() == "bearer":
        token = credentials.credentials
    else:
        query_token = request.query_params.get("access_token")
        if query_token:
            token = query_token
    if not token:
        raise _unauthorized("未提供访问令牌，请先登录（POST /api/v1/auth/login）。")

    payload = decode_access_token(token)
    try:
        user_id = uuid.UUID(str(payload["sub"]))
    except ValueError as exc:
        raise _unauthorized("令牌主体非法，请重新登录。") from exc

    user = await session.get(User, user_id)
    if user is None or not bool(user.is_active):
        raise AppError("user_inactive", "账号不存在或已被停用。", 401, details={"next_action": "login"})
    return user


def is_admin(user: User) -> bool:
    return bool(user.is_admin)
