"""追溯查询接口：POST /api/v1/query/trace、POST /api/v1/query/path（TASK-010）。"""
from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.db import get_db_session
from app.schemas.query import PathRequest, PathResponse, TraceRequest, TraceResponse
from app.services.query.trace_engine import run_path, run_trace

router = APIRouter(prefix="/query")


@router.post(
    "/trace",
    response_model=TraceResponse,
    summary="多跳追溯：从起点按方向/边类型过滤展开（递归 CTE，防环，超限优雅截断）",
)
async def trace_graph(
    request: TraceRequest, session: AsyncSession = Depends(get_db_session)
) -> TraceResponse:
    summary = await run_trace(
        session,
        workspace_id=request.workspace_id,
        start_item_id=request.start_item_id,
        direction=request.direction,
        include=request.edge_sids.include,
        exclude=request.edge_sids.exclude,
        max_depth=request.max_depth,
        max_nodes=request.max_nodes,
    )
    return TraceResponse.model_validate(summary)


@router.post(
    "/path",
    response_model=PathResponse,
    summary="路径查询：搜索起点到终点的最短路径（BFS 防环）",
)
async def find_path(
    request: PathRequest, session: AsyncSession = Depends(get_db_session)
) -> PathResponse:
    summary = await run_path(
        session,
        workspace_id=request.workspace_id,
        start_item_id=request.start_item_id,
        target_item_id=request.target_item_id,
        direction=request.direction,
        include=request.edge_sids.include,
        exclude=request.edge_sids.exclude,
        max_depth=request.max_depth,
        max_nodes=request.max_nodes,
    )
    return PathResponse.model_validate(summary)
