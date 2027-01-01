"""一致性检查接口：规则清单、执行检查、查询 run/findings（TASK-011）。"""
from __future__ import annotations

import uuid
from typing import Any

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.v1.meta import get_workspace_or_404
from app.core.db import get_db_session
from app.core.exceptions import AppError
from app.models import ConsistencyFinding, ConsistencyRun
from app.services.checker.engine import mark_run_failed, run_consistency_checks
from app.services.checker.rules import RULE_REGISTRY, RULE_PACK_VERSION

router = APIRouter(prefix="/workspaces/{workspace_id}/checks")


class CheckRunRequest(BaseModel):
    """执行检查请求（全部可选：缺省跑全部预置规则）。"""

    model_config = ConfigDict(extra="forbid")

    rule_ids: list[str] | None = Field(default=None, description="要执行的规则 ID（缺省全部）")
    rule_config: dict[str, dict[str, Any]] | None = Field(
        default=None,
        description="按 rule_id 覆盖规则配置（如 trace_chain_broken 的 chains、topology_unbound 的 must_connect）",
    )


class RuleInfoOut(BaseModel):
    model_config = ConfigDict(extra="forbid")

    rule_id: str
    name: str
    description: str
    severity: str
    default_config: dict[str, Any]


class RulePackOut(BaseModel):
    model_config = ConfigDict(extra="forbid")

    rule_pack_version: str
    rules: list[RuleInfoOut]


class CheckRunOut(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: uuid.UUID
    workspace_id: uuid.UUID
    rule_pack_version: str | None
    status: str
    summary_json: dict[str, Any] | None
    triggered_by: uuid.UUID | None
    started_at: str | None
    finished_at: str | None
    finding_count: int


class CheckRunsOut(BaseModel):
    model_config = ConfigDict(extra="forbid")

    runs: list[CheckRunOut]
    total: int
    limit: int
    offset: int
    has_more: bool


class FindingOut(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: uuid.UUID
    rule_id: str
    severity: str
    target_type: str
    target_id: uuid.UUID | None
    target_external_xid: str | None
    message: str
    suggestion: str | None
    details: dict[str, Any] | None


class CheckRunDetailOut(CheckRunOut):
    model_config = ConfigDict(extra="forbid")

    findings: list[FindingOut]
    findings_total: int
    findings_limit: int
    findings_offset: int
    findings_has_more: bool


@router.get("/rules", response_model=RulePackOut, summary="预置规则包清单")
async def list_rules(workspace_id: uuid.UUID, session: AsyncSession = Depends(get_db_session)) -> RulePackOut:
    await get_workspace_or_404(session, workspace_id)
    return RulePackOut(
        rule_pack_version=RULE_PACK_VERSION,
        rules=[
            RuleInfoOut(
                rule_id=spec.rule_id,
                name=spec.name,
                description=spec.description,
                severity=spec.severity.value,
                default_config=spec.default_config,
            )
            for spec in RULE_REGISTRY.values()
        ],
    )


@router.post("/run", response_model=CheckRunOut, summary="执行一致性检查（同步，结果持久化）")
async def run_checks(
    workspace_id: uuid.UUID,
    request: CheckRunRequest | None = None,
    session: AsyncSession = Depends(get_db_session),
) -> CheckRunOut:
    request = request or CheckRunRequest()
    await get_workspace_or_404(session, workspace_id)
    result = await run_consistency_checks(
        session,
        workspace_id=workspace_id,
        rule_ids=request.rule_ids,
        rule_config=request.rule_config,
    )
    return await _run_out(session, workspace_id, result["run_id"])


async def _run_out(session: AsyncSession, workspace_id: uuid.UUID, run_id: uuid.UUID) -> CheckRunOut:
    run = await session.get(ConsistencyRun, run_id)
    if run is None or run.workspace_id != workspace_id:
        raise AppError(
            "run_not_found",
            f"Consistency run {run_id} was not found in workspace {workspace_id}.",
            404,
            details={"run_id": str(run_id), "workspace_id": str(workspace_id)},
        )
    finding_count = int(
        await session.scalar(
            select(func.count()).select_from(ConsistencyFinding).where(ConsistencyFinding.run_id == run.id)
        )
        or 0
    )
    return CheckRunOut(
        id=run.id,
        workspace_id=run.workspace_id,
        rule_pack_version=run.rule_pack_version,
        status=run.status.value if not isinstance(run.status, str) else run.status,
        summary_json=run.summary_json,
        triggered_by=run.triggered_by,
        started_at=run.started_at.isoformat() if run.started_at else None,
        finished_at=run.finished_at.isoformat() if run.finished_at else None,
        finding_count=finding_count,
    )


@router.get("/runs", response_model=CheckRunsOut, summary="检查执行记录列表（分页）")
async def list_runs(
    workspace_id: uuid.UUID,
    limit: int = Query(default=20, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    session: AsyncSession = Depends(get_db_session),
) -> CheckRunsOut:
    await get_workspace_or_404(session, workspace_id)
    total = int(
        await session.scalar(
            select(func.count())
            .select_from(ConsistencyRun)
            .where(ConsistencyRun.workspace_id == workspace_id)
        )
        or 0
    )
    runs = (
        await session.execute(
            select(ConsistencyRun)
            .where(ConsistencyRun.workspace_id == workspace_id)
            .order_by(ConsistencyRun.created_at.desc(), ConsistencyRun.id.asc())
            .limit(limit)
            .offset(offset)
        )
    ).scalars().all()
    counts = dict(
        (
            await session.execute(
                select(ConsistencyFinding.run_id, func.count())
                .join(ConsistencyRun, ConsistencyFinding.run_id == ConsistencyRun.id)
                .where(ConsistencyRun.workspace_id == workspace_id)
                .group_by(ConsistencyFinding.run_id)
            )
        ).all()
    )
    items = []
    for run in runs:
        items.append(
            CheckRunOut(
                id=run.id,
                workspace_id=run.workspace_id,
                rule_pack_version=run.rule_pack_version,
                status=run.status.value if not isinstance(run.status, str) else run.status,
                summary_json=run.summary_json,
                triggered_by=run.triggered_by,
                started_at=run.started_at.isoformat() if run.started_at else None,
                finished_at=run.finished_at.isoformat() if run.finished_at else None,
                finding_count=int(counts.get(run.id, 0)),
            )
        )
    return CheckRunsOut(runs=items, total=total, limit=limit, offset=offset, has_more=offset + len(items) < total)


@router.get("/runs/{run_id}", response_model=CheckRunDetailOut, summary="检查执行详情（含 findings，分页）")
async def get_run(
    workspace_id: uuid.UUID,
    run_id: uuid.UUID,
    findings_limit: int = Query(default=100, ge=1, le=1000),
    findings_offset: int = Query(default=0, ge=0),
    session: AsyncSession = Depends(get_db_session),
) -> CheckRunDetailOut:
    base = await _run_out(session, workspace_id, run_id)
    total = int(
        await session.scalar(
            select(func.count()).select_from(ConsistencyFinding).where(ConsistencyFinding.run_id == run_id)
        )
        or 0
    )
    rows = (
        await session.execute(
            select(ConsistencyFinding)
            .where(ConsistencyFinding.run_id == run_id)
            .order_by(ConsistencyFinding.rule_id.asc(), ConsistencyFinding.target_external_xid.asc())
            .limit(findings_limit)
            .offset(findings_offset)
        )
    ).scalars().all()
    findings = [
        FindingOut(
            id=f.id,
            rule_id=f.rule_id,
            severity=f.severity.value if not isinstance(f.severity, str) else f.severity,
            target_type=f.target_type,
            target_id=f.target_id,
            target_external_xid=f.target_external_xid,
            message=f.message,
            suggestion=f.suggestion,
            details=f.details,
        )
        for f in rows
    ]
    return CheckRunDetailOut(
        **base.model_dump(),
        findings=findings,
        findings_total=total,
        findings_limit=findings_limit,
        findings_offset=findings_offset,
        findings_has_more=findings_offset + len(findings) < total,
    )
