"""导入作业查询与 SSE 进度推送（TASK-013）。

- ``GET /api/v1/import-jobs/{job_id}``：作业状态 JSON；
- ``GET /api/v1/import-jobs/{job_id}/events``：SSE 事件流（progress → done/failed）。
"""
from __future__ import annotations

import asyncio
import logging
import uuid

from fastapi import APIRouter, Depends
from fastapi.responses import JSONResponse, StreamingResponse
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.db import get_db_session, get_session_factory
from app.core.exceptions import AppError
from app.models import ImportJob
from app.models.enums import ImportJobStatus

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/import-jobs")

_TERMINAL = {ImportJobStatus.SUCCEEDED, ImportJobStatus.FAILED}


def _job_payload(job: ImportJob) -> dict:
    return {
        "job_id": str(job.id),
        "workspace_id": str(job.workspace_id) if job.workspace_id else None,
        "source_type": job.source_type.value if not isinstance(job.source_type, str) else job.source_type,
        "filename": job.filename,
        "status": job.status.value if not isinstance(job.status, str) else job.status,
        "progress": int(job.progress),
        "stats_json": job.stats_json,
        "warnings_json": job.warnings_json,
        "error_message": job.error_message,
        "started_at": job.started_at.isoformat() if job.started_at else None,
        "finished_at": job.finished_at.isoformat() if job.finished_at else None,
    }


async def _get_job_or_404(session: AsyncSession, job_id: uuid.UUID) -> ImportJob:
    job = await session.get(ImportJob, job_id)
    if job is None:
        raise AppError(
            "import_job_not_found",
            f"Import job {job_id} was not found.",
            404,
            details={"job_id": str(job_id)},
        )
    return job


@router.get("/{job_id}", summary="导入作业状态")
async def get_import_job(
    job_id: uuid.UUID, session: AsyncSession = Depends(get_db_session)
) -> JSONResponse:
    job = await _get_job_or_404(session, job_id)
    return JSONResponse(content=_job_payload(job))


@router.get("/{job_id}/events", summary="导入作业 SSE 进度流（progress → done/failed）")
async def import_job_events(job_id: uuid.UUID) -> StreamingResponse:
    factory = get_session_factory()

    async def event_stream():
        last_payload: dict | None = None
        # 事件流轮询作业行，直到进入终态；发送 progress 与终态 done/failed
        for _ in range(600):  # 上限约 5 分钟，防止悬挂连接
            try:
                async with factory() as session:
                    job = await session.get(ImportJob, job_id)
                    if job is None:
                        yield "event: failed\ndata: {\"error\": \"import_job_not_found\"}\n\n"
                        return
                    payload = _job_payload(job)
            except Exception as exc:  # noqa: BLE001 - SSE 生成器内吞掉连接抖动
                logger.warning("import job SSE poll failed: %s", exc)
                await asyncio.sleep(0.5)
                continue

            status = payload["status"]
            if payload != last_payload:
                if status in ("succeeded", "failed"):
                    event = "done" if status == "succeeded" else "failed"
                    yield f"event: {event}\ndata: {json_payload(payload)}\n\n"
                    return
                yield f"event: progress\ndata: {json_payload(payload)}\n\n"
                last_payload = payload
            await asyncio.sleep(0.4)
        yield "event: failed\ndata: {\"error\": \"event_stream_timeout\"}\n\n"

    return StreamingResponse(
        event_stream(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


def json_payload(payload: dict) -> str:
    import json

    return json.dumps(payload, ensure_ascii=False, default=str)
