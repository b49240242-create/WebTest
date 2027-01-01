"""多跳追溯与路径查询引擎（TASK-010）。

- ``run_trace``：使用方言无关的递归 CTE（``WITH RECURSIVE`` + 深度上限终止）展开多跳关系，
  环路（A→B→A）因 ``depth < max_depth`` 自然终止，不会死循环；
- ``run_path``：按层 BFS（每层一条 SQL）搜索起点到终点的最短路径，visited 集合防环。
"""
from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy import bindparam, or_, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import AppError
from app.models import Item, MetaPartType, Part
from app.models.enums import VersionStatus

_VALID_DIRECTIONS = ("out", "in", "both")


def _fmt_uuid(value: uuid.UUID, dialect: str) -> str:
    """裸 SQL 绑定参数：SQLite 存 CHAR(32) hex，PostgreSQL 用原生 UUID 文本。"""
    return value.hex if dialect == "sqlite" else str(value)


def _to_uuid(value: Any) -> uuid.UUID:
    """结果行反解：SQLite 返回 hex 字符串，PostgreSQL 返回 uuid.UUID。"""
    if isinstance(value, uuid.UUID):
        return value
    return uuid.UUID(str(value))


def _check_direction(direction: str) -> str:
    if direction not in _VALID_DIRECTIONS:
        raise AppError(
            "invalid_direction",
            f"Unknown direction {direction!r}; expected one of: " + ", ".join(_VALID_DIRECTIONS) + ".",
            400,
            details={"direction": direction, "allowed": list(_VALID_DIRECTIONS)},
        )
    return direction


async def _check_edge_sids(
    session: AsyncSession, workspace_id: uuid.UUID, include: list[str] | None, exclude: list[str] | None
) -> tuple[list[str], list[str]]:
    include = list(include or [])
    exclude = list(exclude or [])
    if not include and not exclude:
        return [], []
    known = {
        sid
        for (sid,) in await session.execute(
            select(MetaPartType.sid).where(MetaPartType.workspace_id == workspace_id)
        )
    }
    unknown = sorted({sid for sid in include + exclude if sid not in known})
    if unknown:
        raise AppError(
            "unknown_part_type_sid",
            "One or more PartType SIDs do not exist in this workspace's meta model.",
            400,
            details={"unknown": unknown},
        )
    return include, exclude


async def _items_by_ids(
    session: AsyncSession, workspace_id: uuid.UUID, ids: list[uuid.UUID]
) -> dict[uuid.UUID, Item]:
    if not ids:
        return {}
    rows = await session.execute(
        select(Item).where(Item.workspace_id == workspace_id, Item.id.in_(ids))
    )
    return {item.id: item for item in rows.scalars()}


def _node_out(item: Item, depth: int) -> dict[str, Any]:
    status = item.status.value if isinstance(item.status, VersionStatus) else str(item.status)
    return {
        "id": item.id,
        "external_xid": item.external_xid,
        "item_type_sid": item.item_type_sid,
        "name": item.name,
        "status": status,
        "depth": depth,
    }


def _edge_out(part: Part) -> dict[str, Any]:
    return {
        "part_id": part.id,
        "part_type_sid": part.part_type_sid,
        "owner_item_id": part.owner_item_id,
        "def_item_id": part.def_item_id,
        "external_xid": part.external_xid,
        "part_name": part.part_name,
    }


async def _fetch_edges_by_ids(
    session: AsyncSession, workspace_id: uuid.UUID, part_ids: list[uuid.UUID]
) -> list[Part]:
    if not part_ids:
        return []
    rows = await session.execute(
        select(Part).where(Part.workspace_id == workspace_id, Part.id.in_(part_ids))
    )
    return list(rows.scalars())


async def _start_item(session: AsyncSession, workspace_id: uuid.UUID, item_id: uuid.UUID) -> Item:
    item = await session.get(Item, item_id)
    if item is None or item.workspace_id != workspace_id:
        raise AppError(
            "item_not_found",
            f"Item {item_id} was not found in workspace {workspace_id}.",
            404,
            details={"item_id": str(item_id), "workspace_id": str(workspace_id)},
        )
    return item


async def run_trace(
    session: AsyncSession,
    *,
    workspace_id: uuid.UUID,
    start_item_id: uuid.UUID,
    direction: str = "out",
    include: list[str] | None = None,
    exclude: list[str] | None = None,
    max_depth: int = 6,
    max_nodes: int = 500,
) -> dict[str, Any]:
    """从起点出发按方向与边类型过滤做递归 CTE 多跳展开，返回 {nodes, edges, truncated, warnings}。"""
    _check_direction(direction)
    include, exclude = await _check_edge_sids(session, workspace_id, include, exclude)
    await _start_item(session, workspace_id, start_item_id)

    # 边类型过滤条件（expanding 绑定参数，SQLite / PostgreSQL 行为一致）
    edge_sql = ""
    bind_params: dict[str, Any] = {}
    if include:
        edge_sql += " AND p.part_type_sid IN :include_sids"
        bind_params["include_sids"] = list(include)
    if exclude:
        edge_sql += " AND p.part_type_sid NOT IN :exclude_sids"
        bind_params["exclude_sids"] = list(exclude)

    # 递归 CTE：深度上限（depth < max_depth）保证环路必然终止；
    # UNION 对 (item_id, depth, part_id) 去重，抑制同层重复展开。
    # 比较一律用原生列（UUID），不做字符串拼接，SQLite(CHAR32) / PostgreSQL(UUID) 行为一致。
    sql = text(
        f"""
        WITH RECURSIVE trace(item_id, depth, part_id) AS (
            SELECT :start_id, 0, NULL
            UNION
            SELECT
                CASE WHEN p.owner_item_id = t.item_id THEN p.def_item_id ELSE p.owner_item_id END,
                t.depth + 1,
                p.id
            FROM trace t
            JOIN parts p ON p.workspace_id = :ws
                AND (
                    (:dir = 'out' AND p.owner_item_id = t.item_id)
                    OR (:dir = 'in' AND p.def_item_id = t.item_id)
                    OR (:dir = 'both' AND (p.owner_item_id = t.item_id OR p.def_item_id = t.item_id))
                )
            WHERE t.depth < :max_depth
              AND (CASE WHEN p.owner_item_id = t.item_id THEN p.def_item_id ELSE p.owner_item_id END) IS NOT NULL
              {edge_sql}
        )
        SELECT item_id, MIN(depth) AS depth FROM trace GROUP BY item_id
        """
    )

    dialect = session.bind.dialect.name if session.bind is not None else "sqlite"
    params: dict[str, Any] = {
        "start_id": _fmt_uuid(start_item_id, dialect),
        "ws": _fmt_uuid(workspace_id, dialect),
        "dir": direction,
        "max_depth": max_depth,
        **bind_params,
    }
    # 仅注册 SQL 文本中实际存在的 expanding 参数（空列表时该条件不出现在 SQL 中）
    present = [name for name in ("include_sids", "exclude_sids") if f":{name}" in sql.text]
    if present:
        sql = sql.bindparams(*[bindparam(name, expanding=True) for name in present])

    result = await session.execute(sql, params)
    rows = result.all()

    depth_by_id: dict[uuid.UUID, int] = {_to_uuid(row[0]): int(row[1]) for row in rows}
    truncated = len(depth_by_id) > max_nodes
    warnings: list[str] = []
    if truncated:
        warnings.append(
            f"Graph expansion reached {len(depth_by_id)} nodes; truncated to the first {max_nodes} by depth."
        )
        kept_ids = sorted(depth_by_id, key=lambda i: (depth_by_id[i], str(i)))[:max_nodes]
        depth_by_id = {i: depth_by_id[i] for i in kept_ids}

    items = await _items_by_ids(session, workspace_id, list(depth_by_id))
    nodes = [
        _node_out(items[i], depth_by_id[i])
        for i in sorted(depth_by_id, key=lambda i: (depth_by_id[i], str(i)))
    ]

    # 遍历边：与 CTE 相同的方向与边类型条件，从 parts 表按端点集合查询；
    # 仅保留两端都落在返回节点集内的边，保证图自洽可渲染
    edge_conditions = [Part.workspace_id == workspace_id, Part.def_item_id.is_not(None)]
    if direction == "out":
        edge_conditions.append(Part.owner_item_id.in_(list(depth_by_id)))
    elif direction == "in":
        edge_conditions.append(Part.def_item_id.in_(list(depth_by_id)))
    else:
        edge_conditions.append(
            or_(Part.owner_item_id.in_(list(depth_by_id)), Part.def_item_id.in_(list(depth_by_id)))
        )
    if include:
        edge_conditions.append(Part.part_type_sid.in_(include))
    if exclude:
        edge_conditions.append(Part.part_type_sid.notin_(exclude))
    parts = (await session.execute(select(Part).where(*edge_conditions))).scalars().all()
    edges = [
        _edge_out(p) for p in parts if p.owner_item_id in depth_by_id or p.def_item_id in depth_by_id
    ]
    edges.sort(key=lambda e: str(e["part_id"]))
    return {"nodes": nodes, "edges": edges, "truncated": truncated, "warnings": warnings}


async def run_path(
    session: AsyncSession,
    *,
    workspace_id: uuid.UUID,
    start_item_id: uuid.UUID,
    target_item_id: uuid.UUID,
    direction: str = "both",
    include: list[str] | None = None,
    exclude: list[str] | None = None,
    max_depth: int = 6,
    max_nodes: int = 500,
) -> dict[str, Any]:
    """按层 BFS 搜索 start→target 最短路径；visited 集合防环，访问节点数受 max_nodes 限制。"""
    _check_direction(direction)
    include, exclude = await _check_edge_sids(session, workspace_id, include, exclude)
    await _start_item(session, workspace_id, start_item_id)
    target = await session.get(Item, target_item_id)
    if target is None or target.workspace_id != workspace_id:
        raise AppError(
            "item_not_found",
            f"Target item {target_item_id} was not found in workspace {workspace_id}.",
            404,
            details={"item_id": str(target_item_id), "workspace_id": str(workspace_id)},
        )

    if start_item_id == target_item_id:
        return {
            "found": True,
            "nodes": [_node_out(target, 0)],
            "edges": [],
            "truncated": False,
            "warnings": [],
        }

    # visited: item_id -> (depth, parent_item_id, part_id)
    visited: dict[uuid.UUID, tuple[int, uuid.UUID | None, uuid.UUID | None]] = {
        start_item_id: (0, None, None)
    }
    truncated = False
    warnings: list[str] = []
    found = False

    edge_sql = ""
    bind_params: dict[str, Any] = {}
    if include:
        edge_sql += " AND p.part_type_sid IN :include_sids"
        bind_params["include_sids"] = list(include)
    if exclude:
        edge_sql += " AND p.part_type_sid NOT IN :exclude_sids"
        bind_params["exclude_sids"] = list(exclude)

    frontier: list[uuid.UUID] = [start_item_id]
    for depth in range(1, max_depth + 1):
        if not frontier:
            break
        # 每层一条 SQL：out 只沿 owner→def 展开；in 只沿 def→owner 展开；both 两个方向
        if direction == "out":
            edge_cond = "p.owner_item_id IN :frontier_ids"
        elif direction == "in":
            edge_cond = "p.def_item_id IN :frontier_ids"
        else:
            edge_cond = "p.owner_item_id IN :frontier_ids OR p.def_item_id IN :frontier_ids"
        stmt = text(
            f"""
            SELECT p.id, p.owner_item_id, p.def_item_id
            FROM parts p
            WHERE p.workspace_id = :ws
              AND p.def_item_id IS NOT NULL
              {edge_sql}
              AND ({edge_cond})
            """
        )
        present = [name for name in ("include_sids", "exclude_sids") if f":{name}" in stmt.text]
        expanding = [bindparam(name, expanding=True) for name in present]
        expanding.append(bindparam("frontier_ids", expanding=True))
        stmt = stmt.bindparams(*expanding)

        dialect = session.bind.dialect.name if session.bind is not None else "sqlite"
        rows = (
            await session.execute(
                stmt,
                {
                    "ws": _fmt_uuid(workspace_id, dialect),
                    "frontier_ids": [_fmt_uuid(i, dialect) for i in frontier],
                    **bind_params,
                },
            )
        ).all()

        next_frontier: list[uuid.UUID] = []
        frontier_set = set(frontier)
        for raw_part, raw_owner, raw_def in rows:
            part_id, owner_id, def_id = _to_uuid(raw_part), _to_uuid(raw_owner), _to_uuid(raw_def)
            if owner_id == def_id:
                continue
            # 按方向确定邻居与父节点：out → owner 在 frontier 时邻居是 def；in → def 在 frontier 时邻居是 owner；both → 任一端
            if direction == "out":
                if owner_id not in frontier_set or def_id in visited:
                    continue
                neighbor, parent = def_id, owner_id
            elif direction == "in":
                if def_id not in frontier_set or owner_id in visited:
                    continue
                neighbor, parent = owner_id, def_id
            else:
                if owner_id in visited and def_id not in visited:
                    neighbor, parent = def_id, owner_id
                elif def_id in visited and owner_id not in visited:
                    neighbor, parent = owner_id, def_id
                else:
                    continue
            visited[neighbor] = (depth, parent, part_id)
            next_frontier.append(neighbor)
            if neighbor == target_item_id:
                found = True
                break
        if found:
            break
        if len(visited) >= max_nodes:
            truncated = True
            warnings.append(
                f"Path search visited {len(visited)} nodes without reaching the target; stopped by max_nodes."
            )
            break
        frontier = next_frontier

    if not found:
        return {"found": False, "nodes": [], "edges": [], "truncated": truncated, "warnings": warnings}

    # 回溯路径
    chain: list[uuid.UUID] = [target_item_id]
    cur = target_item_id
    while True:
        _, parent, part_id = visited[cur]
        if parent is None:
            break
        chain.append(parent)
        cur = parent
    chain.reverse()

    items = await _items_by_ids(session, workspace_id, chain)
    nodes = [_node_out(items[i], visited[i][0]) for i in chain]
    edge_ids = [visited[i][2] for i in chain[1:]]
    parts = await _fetch_edges_by_ids(session, workspace_id, [e for e in edge_ids if e is not None])
    part_by_id = {p.id: p for p in parts}
    edges = [_edge_out(part_by_id[e]) for e in edge_ids if e in part_by_id]
    return {"found": True, "nodes": nodes, "edges": edges, "truncated": truncated, "warnings": warnings}
