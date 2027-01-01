"""认证与 ACL 的请求/响应模型（TASK-018）。"""
from __future__ import annotations

import uuid
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator


class LoginRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    username: str = Field(min_length=1, max_length=100)
    password: str = Field(min_length=1, max_length=200)


class UserOut(BaseModel):
    id: str
    username: str
    display_name: str | None = None
    email: str | None = None
    is_admin: bool
    is_active: bool


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    expires_in: int
    user: UserOut


class UserCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    username: str = Field(min_length=1, max_length=100)
    password: str = Field(min_length=6, max_length=200)
    display_name: str | None = Field(default=None, max_length=200)
    email: str | None = Field(default=None, max_length=255)
    is_admin: bool = False

    @field_validator("username")
    @classmethod
    def _strip_username(cls, value: str) -> str:
        stripped = value.strip()
        if not stripped:
            raise ValueError("username must not be blank")
        return stripped


class UserListResponse(BaseModel):
    items: list[UserOut]
    total: int


class AclGrantRequest(BaseModel):
    """授予/更新 Library 级 ACL（按 library+principal 唯一键 upsert）。"""

    model_config = ConfigDict(extra="forbid")

    principal_type: Literal["user", "group"]
    principal_id: uuid.UUID
    permission: Literal["read", "write", "release", "admin"]


class AclOut(BaseModel):
    id: str
    library_id: str
    principal_type: str
    principal_id: str
    permission: str
    created_at: str | None = None


class AclListResponse(BaseModel):
    items: list[AclOut]
    total: int
