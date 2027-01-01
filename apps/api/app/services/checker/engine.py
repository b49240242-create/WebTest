"""一致性检查引擎：执行规则、持久化 run/findings（TASK-011）。"""
from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import AppError
from app.models import ConsistencyFinding, ConsistencyRun
from app.models.enums import RunStatus
from app.services.checker.rules import RULE_REGISTRY, RULE_PACK_VERSION, FindingDraft, _load_session_data


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


async def run_consistency_checks(
    session: AsyncSession,
    *,
    workspace_id: uuid.UUID,
    rule_ids: list[str] | None = None,
    rule_config: dict[str, dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """执行一致性检查并持久化结果。返回 {run_id, status, summary}。"""
    if rule_ids:
        unknown = [rid for rid in rule_ids if rid not in RULE_REGISTRY]
        if unknown:
            raise AppError(
                "unknown_rule_id",
                "One or more rule_ids are not in the preset rule pack.",
                400,
                details={"unknown": unknown, "known": sorted(RULE_REGISTRY)},
            )
        selected = [RULE_REGISTRY[rid] for rid in rule_ids]
    else:
        selected = list(RULE_REGISTRY.values())

    rule_config = rule_config or {}

    started_at = _utcnow()
    run = ConsistencyRun(
        id=uuid.uuid4(),
        workspace_id=workspace_id,
        rule_pack_version=RULE_PACK_VERSION,
        status=RunStatus.RUNNING,
        started_at=started_at,
    )
    session.add(run)
    await session.flush()

    findings: list[FindingDraft] = []
    rule_summaries: dict[str, dict[str, Any]] = {}
    data = await _load_session_data(session, workspace_id)

    try:
        for spec in selected:
            try:
                config = {**spec.default_config, **(rule_config.get(spec.rule_id) or {})}
                drafts = spec.check(session, workspace_id, config, data) or []
                rule_summaries[spec.rule_id] = {"finding_count": len(drafts)}
                findings.extend(drafts)
            except Exception as exc:  # 单条规则失败不阻断整个 run
                rule_summaries[spec.rule_id] = {"finding_count": 0, "error": str(exc)[:300]}

        now = _utcnow()
        severity_counts: dict[str, int] = {}
        for draft in findings:
            severity_counts[draft.severity.value] = severity_counts.get(draft.severity.value, 0) + 1
            session.add(
                ConsistencyFinding(
                    id=uuid.uuid4(),
                    run_id=run.id,
                    rule_id=draft.rule_id,
                    severity=draft.severity,
                    target_type=draft.target_type,
                    target_id=uuid.UUID(draft.target_id) if draft.target_id else None,
                    target_external_xid=draft.target_external_xid,
                    message=draft.message,
                    suggestion=draft.suggestion,
                    details=draft.details,
                    created_at=now,
                )
            )

        summary = {
            "rules_executed": [spec.rule_id for spec in selected],
            "rule_summaries": rule_summaries,
            "total_findings": len(findings),
            "severity_counts": severity_counts,
        }
        run.status = RunStatus.SUCCEEDED
        run.summary_json = summary
        run.finished_at = _utcnow()
        await session.commit()
        return {"run_id": run.id, "status": run.status.value, "summary": summary}
    except Exception as exc:
        # 回滚 findings，再单独落一条 FAILED 的 run 记录（保留可追溯性）
        await session.rollback()
        failed = ConsistencyRun(
            id=uuid.uuid4(),
            workspace_id=workspace_id,
            rule_pack_version=RULE_PACK_VERSION,
            status=RunStatus.FAILED,
            started_at=started_at,
            finished_at=_utcnow(),
            summary_json={"error": str(exc)[:300]},
        )
        session.add(failed)
        await session.commit()
        raise AppError(
            "check_run_failed",
            "Consistency check execution failed; a FAILED run record was persisted.",
            500,
            details={"run_id": str(failed.id), "reason": str(exc)[:300]},
        ) from exc


async def mark_run_failed(session: AsyncSession, run_id: uuid.UUID, message: str) -> None:
    """引擎异常兜底：把 RUNNING 的 run 标记为 FAILED。"""
    run = await session.get(ConsistencyRun, run_id)
    if run is not None:
        run.status = RunStatus.FAILED
        run.summary_json = {"error": message[:300]}
        run.finished_at = _utcnow()
        await session.commit()
