"""一致性检查规则（TASK-011）。

预置规则全部为声明式配置（配置通过 ``rule_config`` 传入，缺省值针对通用元模型）：
- ``dangling_edge``：悬空边（``parts.def_item_id`` 为空）
- ``edge_type_mismatch``：边的 owner/def 端类型与 PartType 定义不匹配
- ``required_attribute_missing``：绑定声明 ``is_required`` 的属性缺失
- ``enum_value_invalid``：枚举属性值不在 ``enum_values`` 白名单内
- ``trace_chain_broken``：追溯链断链（链上非首/末类型节点缺上游或下游边）
- ``topology_unbound``：拓扑未绑定（指定类型节点缺少指定 PartType 连接）
"""
from __future__ import annotations

import json
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Item, MetaAttributeType, MetaPartType, MetaTypeAttribute, Part
from app.models.enums import BindingKind, Severity

RULE_PACK_VERSION = "preset-1"


@dataclass
class FindingDraft:
    rule_id: str
    severity: Severity
    target_type: str
    target_id: str | None
    target_external_xid: str | None
    message: str
    suggestion: str | None = None
    details: dict[str, Any] | None = None


@dataclass
class RuleSpec:
    rule_id: str
    name: str
    description: str
    severity: Severity
    default_config: dict[str, Any] = field(default_factory=dict)
    check: Callable[..., list[FindingDraft]] = None  # type: ignore[assignment]


async def _load_session_data(session: AsyncSession, workspace_id) -> dict[str, Any]:
    items = (
        (await session.execute(select(Item).where(Item.workspace_id == workspace_id))).scalars().all()
    )
    parts = (
        (await session.execute(select(Part).where(Part.workspace_id == workspace_id))).scalars().all()
    )
    part_types = {
        pt.sid: pt
        for pt in (
            await session.execute(select(MetaPartType).where(MetaPartType.workspace_id == workspace_id))
        ).scalars()
    }
    attr_types = {
        at.sid: at
        for at in (
            await session.execute(select(MetaAttributeType).where(MetaAttributeType.workspace_id == workspace_id))
        ).scalars()
    }
    bindings = (
        (
            await session.execute(
                select(MetaTypeAttribute).where(MetaTypeAttribute.workspace_id == workspace_id)
            )
        )
        .scalars()
        .all()
    )
    return {
        "items": items,
        "parts": parts,
        "part_types": part_types,
        "attr_types": attr_types,
        "bindings": bindings,
    }


def check_dangling_edge(session, workspace_id, config, data) -> list[FindingDraft]:
    findings: list[FindingDraft] = []
    item_by_id = {it.id: it for it in data["items"]}
    for part in data["parts"]:
        if part.def_item_id is None:
            owner = item_by_id.get(part.owner_item_id)
            findings.append(
                FindingDraft(
                    rule_id="dangling_edge",
                    severity=Severity.ERROR,
                    target_type="part",
                    target_id=str(part.id),
                    target_external_xid=part.external_xid,
                    message=(
                        f"Part {part.external_xid or part.id} of type {part.part_type_sid} has no target item"
                        f" (owner {owner.external_xid if owner else part.owner_item_id})."
                    ),
                    suggestion="Re-link the part to an existing item or remove the dangling edge.",
                    details={"part_type_sid": part.part_type_sid},
                )
            )
    return findings


def check_edge_type_mismatch(session, workspace_id, config, data) -> list[FindingDraft]:
    findings: list[FindingDraft] = []
    item_by_id = {it.id: it for it in data["items"]}
    for part in data["parts"]:
        pt = data["part_types"].get(part.part_type_sid)
        if pt is None:
            findings.append(
                FindingDraft(
                    rule_id="edge_type_mismatch",
                    severity=Severity.ERROR,
                    target_type="part",
                    target_id=str(part.id),
                    target_external_xid=part.external_xid,
                    message=f"Part {part.external_xid or part.id} references unknown PartType {part.part_type_sid}.",
                    details={"part_type_sid": part.part_type_sid},
                )
            )
            continue
        owner = item_by_id.get(part.owner_item_id)
        if owner is not None and owner.item_type_sid != pt.owner_item_type_sid:
            findings.append(
                FindingDraft(
                    rule_id="edge_type_mismatch",
                    severity=Severity.ERROR,
                    target_type="part",
                    target_id=str(part.id),
                    target_external_xid=part.external_xid,
                    message=(
                        f"Part {part.external_xid or part.id} owner item type {owner.item_type_sid}"
                        f" does not match PartType owner {pt.owner_item_type_sid}."
                    ),
                    suggestion="Move the edge to an item of the declared owner type or fix the PartType definition.",
                    details={"owner_type": owner.item_type_sid, "expected": pt.owner_item_type_sid},
                )
            )
        def_item = item_by_id.get(part.def_item_id) if part.def_item_id is not None else None
        if def_item is not None and def_item.item_type_sid != pt.def_obj_type_sid:
            findings.append(
                FindingDraft(
                    rule_id="edge_type_mismatch",
                    severity=Severity.ERROR,
                    target_type="part",
                    target_id=str(part.id),
                    target_external_xid=part.external_xid,
                    message=(
                        f"Part {part.external_xid or part.id} target item type {def_item.item_type_sid}"
                        f" does not match PartType target {pt.def_obj_type_sid}."
                    ),
                    suggestion="Re-link the edge to an item of the declared target type or fix the PartType definition.",
                    details={"def_type": def_item.item_type_sid, "expected": pt.def_obj_type_sid},
                )
            )
    return findings


def check_required_attribute_missing(session, workspace_id, config, data) -> list[FindingDraft]:
    findings: list[FindingDraft] = []
    required = [b for b in data["bindings"] if b.bind_type == BindingKind.ITEM and b.is_required]
    for item in data["items"]:
        attrs = item.attributes if isinstance(item.attributes, dict) else {}
        for binding in required:
            if binding.owner_type_sid != item.item_type_sid:
                continue
            value = attrs.get(binding.attribute_type_sid)
            if value is None or value == "" or (isinstance(value, list) and not value):
                findings.append(
                    FindingDraft(
                        rule_id="required_attribute_missing",
                        severity=Severity.ERROR,
                        target_type="item",
                        target_id=str(item.id),
                        target_external_xid=item.external_xid,
                        message=(
                            f"Item {item.external_xid} ({item.item_type_sid}) is missing required attribute"
                            f" {binding.attribute_type_sid}."
                        ),
                        suggestion="Set the attribute value or relax the is_required binding.",
                        details={"attribute_type_sid": binding.attribute_type_sid},
                    )
                )
    return findings


def check_enum_value_invalid(session, workspace_id, config, data) -> list[FindingDraft]:
    findings: list[FindingDraft] = []
    for item in data["items"]:
        attrs = item.attributes if isinstance(item.attributes, dict) else {}
        for sid, value in attrs.items():
            at = data["attr_types"].get(sid)
            if at is None or (at.data_type.value if hasattr(at.data_type, "value") else at.data_type) != "enum":
                continue
            allowed = at.enum_values if at.enum_values is not None else []
            if isinstance(allowed, str):
                try:
                    allowed = json.loads(allowed)
                except (TypeError, ValueError):
                    allowed = []
            values = value if isinstance(value, list) else [value]
            for v in values:
                if v not in allowed:
                    findings.append(
                        FindingDraft(
                            rule_id="enum_value_invalid",
                            severity=Severity.ERROR,
                            target_type="item",
                            target_id=str(item.id),
                            target_external_xid=item.external_xid,
                            message=(
                                f"Item {item.external_xid} attribute {sid} value {v!r}"
                                f" is not in the allowed enum values {allowed!r}."
                            ),
                            suggestion="Use one of the declared enum values or extend the attribute definition.",
                            details={"attribute_type_sid": sid, "value": v, "allowed": allowed},
                        )
                    )
    return findings


def check_trace_chain_broken(session, workspace_id, config, data) -> list[FindingDraft]:
    chains = (config or {}).get("chains") or []
    findings: list[FindingDraft] = []
    # 预建邻接表：owner -> [(part_type_sid, def_id)] / def -> [(part_type_sid, owner_id)]
    out_edges: dict[Any, list[tuple[str, Any]]] = {}
    in_edges: dict[Any, list[tuple[str, Any]]] = {}
    for part in data["parts"]:
        if part.def_item_id is None:
            continue
        out_edges.setdefault(part.owner_item_id, []).append((part.part_type_sid, part.def_item_id))
        in_edges.setdefault(part.def_item_id, []).append((part.part_type_sid, part.owner_item_id))

    items_by_type: dict[str, list[Item]] = {}
    for item in data["items"]:
        items_by_type.setdefault(item.item_type_sid, []).append(item)

    # part 类型到 (owner 类型, def 类型) 的映射，用于校验链路相邻关系
    pt_def = {sid: pt.def_obj_type_sid for sid, pt in data["part_types"].items()}
    pt_owner = {sid: pt.owner_item_type_sid for sid, pt in data["part_types"].items()}

    for chain in chains:
        name = chain.get("name") or "chain"
        steps: list[str] = list(chain.get("steps") or [])
        if len(steps) < 2:
            continue
        for idx, step in enumerate(steps):
            for item in items_by_type.get(step, []):
                if idx > 0:
                    prev_type = steps[idx - 1]
                    upstream = [
                        (pt, owner) for pt, owner in in_edges.get(item.id, []) if pt_owner.get(pt) == prev_type
                    ]
                    if not upstream:
                        findings.append(
                            FindingDraft(
                                rule_id="trace_chain_broken",
                                severity=Severity.ERROR,
                                target_type="item",
                                target_id=str(item.id),
                                target_external_xid=item.external_xid,
                                message=(
                                    f"Item {item.external_xid} ({step}) in chain {name!r} has no upstream"
                                    f" {prev_type} reference."
                                ),
                                suggestion=f"Link the item to a {prev_type} item via the declared chain relation.",
                                details={"chain": name, "step": step, "missing": "upstream", "expected": prev_type},
                            )
                        )
                if idx < len(steps) - 1:
                    next_type = steps[idx + 1]
                    downstream = [
                        (pt, d) for pt, d in out_edges.get(item.id, []) if pt_def.get(pt) == next_type
                    ]
                    if not downstream:
                        findings.append(
                            FindingDraft(
                                rule_id="trace_chain_broken",
                                severity=Severity.ERROR,
                                target_type="item",
                                target_id=str(item.id),
                                target_external_xid=item.external_xid,
                                message=(
                                    f"Item {item.external_xid} ({step}) in chain {name!r} has no downstream"
                                    f" {next_type} reference."
                                ),
                                suggestion=f"Link the item to a {next_type} item via the declared chain relation.",
                                details={"chain": name, "step": step, "missing": "downstream", "expected": next_type},
                            )
                        )
    return findings


def check_topology_unbound(session, workspace_id, config, data) -> list[FindingDraft]:
    must_connect = (config or {}).get("must_connect") or []
    findings: list[FindingDraft] = []
    out_edges: dict[Any, set[str]] = {}
    in_edges: dict[Any, set[str]] = {}
    for part in data["parts"]:
        if part.def_item_id is None:
            continue
        out_edges.setdefault(part.owner_item_id, set()).add(part.part_type_sid)
        in_edges.setdefault(part.def_item_id, set()).add(part.part_type_sid)

    for spec in must_connect:
        item_type = spec.get("item_type_sid")
        part_type = spec.get("part_type_sid")
        direction = spec.get("direction", "out")
        if not item_type or not part_type:
            continue
        for item in data["items"]:
            if item.item_type_sid != item_type:
                continue
            connected = (out_edges if direction == "out" else in_edges).get(item.id, set())
            if part_type not in connected:
                findings.append(
                    FindingDraft(
                        rule_id="topology_unbound",
                        severity=Severity.ERROR,
                        target_type="item",
                        target_id=str(item.id),
                        target_external_xid=item.external_xid,
                        message=(
                            f"Item {item.external_xid} ({item_type}) is not connected via PartType"
                            f" {part_type} (direction={direction})."
                        ),
                        suggestion="Bind the item to the expected topology relation.",
                        details={"part_type_sid": part_type, "direction": direction},
                    )
                )
    return findings


RULE_REGISTRY: dict[str, RuleSpec] = {
    spec.rule_id: spec
    for spec in [
        RuleSpec(
            rule_id="dangling_edge",
            name="Dangling edge",
            description="Part 边缺少目标对象（def_item_id 为空）。",
            severity=Severity.ERROR,
            check=check_dangling_edge,
        ),
        RuleSpec(
            rule_id="edge_type_mismatch",
            name="Edge type mismatch",
            description="边的 owner/def 端类型与 PartType 声明不一致。",
            severity=Severity.ERROR,
            check=check_edge_type_mismatch,
        ),
        RuleSpec(
            rule_id="required_attribute_missing",
            name="Required attribute missing",
            description="绑定声明 is_required 的属性缺失或为空。",
            severity=Severity.ERROR,
            check=check_required_attribute_missing,
        ),
        RuleSpec(
            rule_id="enum_value_invalid",
            name="Invalid enum value",
            description="枚举属性值不在声明白名单内。",
            severity=Severity.ERROR,
            check=check_enum_value_invalid,
        ),
        RuleSpec(
            rule_id="trace_chain_broken",
            name="Trace chain broken",
            description="追溯链断链（链上节点缺上游/下游引用）。",
            severity=Severity.ERROR,
            default_config={"chains": []},
            check=check_trace_chain_broken,
        ),
        RuleSpec(
            rule_id="topology_unbound",
            name="Topology unbound",
            description="指定类型节点缺少必需的 PartType 拓扑连接（如 Endpoint 未绑定 VLAN）。",
            severity=Severity.ERROR,
            default_config={"must_connect": []},
            check=check_topology_unbound,
        ),
    ]
}
