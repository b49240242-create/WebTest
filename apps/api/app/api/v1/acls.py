"""Library 级 ACL 管理接口（TASK-018）。"""
from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends
from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.v1.meta import get_workspace_or_404
from app.core.db import get_db_session
from app.core.exceptions import AppError
from app.core.security import get_current_user
from app.models import Group, Library, LibraryAcl, User
from app.models.enums import Permission, PrincipalType
from app.schemas.auth import AclGrantRequest, AclListResponse, AclOut
from app.services.versioning import log_audit

router = APIRouter(prefix="/workspaces/{workspace_id}", tags=["acls"])


def _iso(value) -> str | None:
    return value.isoformat() if value is not None else None


def _acl_out(row: LibraryAcl) -> AclOut:
    return AclOut(
        id=str(row.id),
        library_id=str(row.library_id),
        principal_type=row.principal_type.value if not isinstance(row.principal_type, str) else row.principal_type,
        principal_id=str(row.principal_id),
        permission=row.permission.value if not isinstance(row.permission, str) else row.permission,
        created_at=_iso(row.created_at),
    )


async def _get_library_or_404(session: AsyncSession, workspace_id: uuid.UUID, library_id: uuid.UUID) -> Library:
    library = await session.get(Library, library_id)
    if library is None or library.workspace_id != workspace_id:
        raise AppError(
            "library_not_found",
            f"Library {library_id} was not found in workspace {workspace_id}.",
            404,
            details={"library_id": str(library_id)},
        )
    return library


async def _ensure_library_admin(session: AsyncSession, workspace_id: uuid.UUID, library: Library, actor: User) -> None:
    """全局管理员或该 Library 的 admin 授权者可管理 ACL。"""
    if bool(actor.is_admin):
        return
    is_library_admin = await session.scalar(
        select(func.count())
        .select_from(LibraryAcl)
        .where(
            LibraryAcl.library_id == library.id,
            LibraryAcl.principal_type == PrincipalType.USER,
            LibraryAcl.principal_id == actor.id,
            LibraryAcl.permission == Permission.ADMIN,
        )
    )
    if not is_library_admin:
        raise AppError(
            "forbidden",
            "管理 Library ACL 需要管理员权限。",
            403,
            details={"required": "admin", "library_id": str(library.id)},
        )


@router.get("/libraries/{library_id}/acls", response_model=AclListResponse, summary="Library ACL 列表")
async def list_library_acls(
    workspace_id: uuid.UUID,
    library_id: uuid.UUID,
    current: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db_session),
) -> AclListResponse:
    await get_workspace_or_404(session, workspace_id)
    library = await _get_library_or_404(session, workspace_id, library_id)
    await _ensure_library_admin(session, workspace_id, library, current)

    rows = list(
        (
            await session.execute(
                select(LibraryAcl)
                .where(LibraryAcl.library_id == library.id)
                .order_by(LibraryAcl.principal_type.asc(), LibraryAcl.principal_id.asc())
            )
        ).scalars()
    )
    return AclListResponse(items=[_acl_out(r) for r in rows], total=len(rows))


@router.put("/libraries/{library_id}/acls", response_model=AclOut, summary="授予/更新 Library ACL（按 principal upsert）")
async def grant_library_acl(
    workspace_id: uuid.UUID,
    library_id: uuid.UUID,
    payload: AclGrantRequest,
    current: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db_session),
) -> AclOut:
    await get_workspace_or_404(session, workspace_id)
    library = await _get_library_or_404(session, workspace_id, library_id)
    await _ensure_library_admin(session, workspace_id, library, current)

    principal_type = PrincipalType(payload.principal_type)

    # 校验主体存在
    if principal_type == PrincipalType.USER:
        principal = await session.get(User, payload.principal_id)
        principal_label = principal.username if principal else None
    else:
        group = await session.get(Group, payload.principal_id)
        principal = group
        principal_label = group.name if group else None
    if principal is None:
        raise AppError(
            "principal_not_found",
            f"{principal_type.value} principal {payload.principal_id} does not exist.",
            404,
            details={"principal_type": principal_type.value, "principal_id": str(payload.principal_id)},
        )

    existing = (
        await session.execute(
            select(LibraryAcl).where(
                LibraryAcl.library_id == library.id,
                LibraryAcl.principal_type == principal_type,
                LibraryAcl.principal_id == payload.principal_id,
            )
        )
    ).scalar_one_or_none()

    permission = Permission(payload.permission)
    before = None
    if existing is not None:
        before = {"permission": existing.permission.value if isinstance(existing.permission, Permission) else str(existing.permission)}
        existing.permission = permission
        acl = existing
    else:
        acl = LibraryAcl(
            library_id=library.id,
            principal_type=principal_type,
            principal_id=payload.principal_id,
            permission=permission,
        )
        session.add(acl)

    await session.flush()
    await log_audit(
        session,
        workspace_id=workspace_id,
        actor=current,
        action="grant_acl",
        object_type="library",
        object_id=library.id,
        object_external_xid=library.name,
        before=before,
        after={
            "principal_type": principal_type.value,
            "principal_id": str(payload.principal_id),
            "principal_label": principal_label,
            "permission": permission.value,
        },
    )
    await session.commit()
    await session.refresh(acl)
    return _acl_out(acl)


@router.delete("/libraries/{library_id}/acls/{acl_id}", status_code=204, summary="撤销 Library ACL")
async def delete_library_acl(
    workspace_id: uuid.UUID,
    library_id: uuid.UUID,
    acl_id: uuid.UUID,
    current: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db_session),
) -> None:
    await get_workspace_or_404(session, workspace_id)
    library = await _get_library_or_404(session, workspace_id, library_id)
    await _ensure_library_admin(session, workspace_id, library, current)

    acl = await session.get(LibraryAcl, acl_id)
    if acl is None or acl.library_id != library.id:
        raise AppError(
            "acl_not_found",
            f"ACL {acl_id} was not found on library {library_id}.",
            404,
            details={"acl_id": str(acl_id)},
        )
    before = {
        "principal_type": acl.principal_type.value if isinstance(acl.principal_type, PrincipalType) else str(acl.principal_type),
        "principal_id": str(acl.principal_id),
        "permission": acl.permission.value if isinstance(acl.permission, Permission) else str(acl.permission),
    }
    await log_audit(
        session,
        workspace_id=workspace_id,
        actor=current,
        action="revoke_acl",
        object_type="library",
        object_id=library.id,
        object_external_xid=library.name,
        before=before,
        after=None,
    )
    await session.execute(delete(LibraryAcl).where(LibraryAcl.id == acl.id))
    await session.commit()
