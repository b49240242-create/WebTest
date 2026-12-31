#!/usr/bin/env python3
"""Generate the fully synthetic, de-identified demo fixture for WebTest (TASK-005).

The script is standard-library only and deterministic: running it twice produces
byte-identical XML/JSON outputs and an identical SQLite snapshot (same keys,
values and ordering).  It emits, into ``--out-dir`` (default: this directory):

- ``model_exchange_demo.xml`` -- a ``<ModelExchange>`` sample containing the full
  synthetic meta model, 48 items (HARA -> SG -> FSC -> FSR -> ECU and
  SOA Service -> Interface -> Endpoint -> VLAN -> Controller) and 49 edges.
  Exactly two items carry a ``<Description>`` with only ``<Binary>`` and no
  ``<Plain>`` so the XML importer can be tested for RVF warning behaviour.
- ``synthetic_demo.sqlite`` -- the same data as a canonical-schema snapshot
  (tables mirror the ORM: workspaces, meta_*, role_mappings, libraries, items,
  parts).  The file itself is git-ignored (``*.sqlite``) and regenerated on demand.
- ``roles.json`` -- a Role Mapping Profile for the workspace.
- ``manifest.json`` -- expected counts, xids and invariant metadata for tests.

Usage::

    python fixtures/synthetic_demo/generate_synthetic_demo.py
    python fixtures/synthetic_demo/generate_synthetic_demo.py --out-dir /tmp/demo
"""
from __future__ import annotations

import argparse
import base64
import hashlib
import json
import re
import sqlite3
import sys
import uuid
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any, Iterable

FIXTURE_NAME = "synthetic_demo"
WORKSPACE_NAME = "Synthetic Demo Workspace"
EXPORT_TS = "2026-01-01T00:00:00Z"
SQL_TS = "2026-01-01 00:00:00.000000"

# Stable, synthetic UUIDs (uuid5) keep every regeneration identical.
_UUID_PREFIX = "webtest.synthetic_demo/"


def _uid(key: str) -> str:
    """Deterministic UUID in SQLite's native 32-hex-char representation."""
    return uuid.uuid5(uuid.NAMESPACE_URL, _UUID_PREFIX + key).hex


# ---------------------------------------------------------------------------
# Meta model definition
# ---------------------------------------------------------------------------
LIBRARIES: list[tuple[str, str, str]] = [
    ("lib-safety", "Safety Library", "Library holding the functional safety artefacts."),
    ("lib-soa", "SOA Library", "Library holding the service-oriented architecture artefacts."),
]

# (sid, name, library_key, description_plain)
ITEM_TYPES: list[tuple[str, str, str, str]] = [
    ("HARA", "Hazardous Event", "lib-safety", "Hazard analysis event of the synthetic demo."),
    ("SG", "Safety Goal", "lib-safety", "Top-level safety goal derived from a hazardous event."),
    ("FSC", "Functional Safety Concept", "lib-safety", "Functional safety concept element."),
    ("FSR", "Functional Safety Requirement", "lib-safety", "Functional safety requirement."),
    ("ECU", "Electronic Control Unit", "lib-safety", "Electronic control unit allocation target."),
    ("SVC", "SOA Service", "lib-soa", "Service-oriented architecture service."),
    ("IFC", "SOA Interface", "lib-soa", "Interface contract exposed by a service."),
    ("EP", "SOA Endpoint", "lib-soa", "Network endpoint binding an interface."),
    ("VLAN", "VLAN", "lib-soa", "Virtual LAN segment."),
    ("CTRL", "Controller", "lib-soa", "Network controller or gateway node."),
]

# ObjTypes share SIDs with ItemTypes so Part.def_obj_type_sid points at the target type.
OBJ_TYPES: list[tuple[str, str, str]] = [
    (sid, name, f"Object type for {name.lower()}.") for sid, name, _, _ in ITEM_TYPES
]

# (sid, name, owner_item_type_sid, def_obj_type_sid, multiplicity, is_reference, description)
PART_TYPES: list[tuple[str, str, str, str, str, bool, str]] = [
    ("PT_HARA_SG", "derivesSafetyGoal", "HARA", "SG", "1..*", False, "A hazardous event derives one or more safety goals."),
    ("PT_SG_FSC", "hasFunctionalSafetyConcept", "SG", "FSC", "1..*", False, "A safety goal is refined by one or more FSC elements."),
    ("PT_FSC_FSR", "refinesRequirement", "FSC", "FSR", "1..*", False, "An FSC element refines into functional safety requirements."),
    ("PT_FSR_ECU", "allocatedTo", "FSR", "ECU", "1..*", False, "A requirement is allocated to an ECU."),
    ("PT_SVC_IFC", "exposesInterface", "SVC", "IFC", "1..*", False, "A service exposes an interface."),
    ("PT_IFC_EP", "bindsEndpoint", "IFC", "EP", "0..*", False, "An interface is bound to network endpoints."),
    ("PT_EP_VLAN", "assignedToVlan", "EP", "VLAN", "0..1", False, "An endpoint is assigned to a VLAN."),
    ("PT_VLAN_CTRL", "hostedByController", "VLAN", "CTRL", "1..*", False, "A VLAN is hosted by a controller or gateway."),
]

# (sid, name, data_type, enum_values, default_value, is_multivalue, unit, description_plain)
ATTRIBUTE_TYPES: list[tuple[str, str, str, list[str] | None, Any | None, bool, str | None, str]] = [
    ("AT_ASIL", "ASIL Rating", "enum", ["QM", "A", "B", "C", "D"], "QM", False, None, "Automotive safety integrity level."),
    ("AT_SEVERITY", "Severity", "enum", ["S0", "S1", "S2", "S3"], "S0", False, None, "Severity class of a hazardous event."),
    ("AT_SAFE_STATE", "Safe State", "string", None, None, False, None, "Safe state description."),
    ("AT_VLAN_ID", "VLAN Identifier", "int", None, None, False, None, "Numeric VLAN identifier."),
    ("AT_IP_SUBNET", "IP Subnet", "string", None, None, False, None, "IPv4 subnet assigned to the endpoint."),
]

# (bind_type, owner_type_sid, attribute_type_sid, is_required, is_primary, sort_order)
TYPE_ATTRIBUTE_BINDINGS: list[tuple[str, str, str, bool, bool, int]] = [
    ("item", "HARA", "AT_SEVERITY", True, False, 0),
    ("item", "SG", "AT_ASIL", True, True, 0),
    ("item", "FSC", "AT_ASIL", True, False, 0),
    ("item", "FSR", "AT_ASIL", True, False, 0),
    ("item", "FSR", "AT_SAFE_STATE", False, False, 1),
    ("item", "VLAN", "AT_VLAN_ID", True, False, 0),
    ("item", "EP", "AT_IP_SUBNET", False, False, 0),
    ("part", "PT_FSR_ECU", "AT_ASIL", False, False, 0),
]

# (logical_role, target_sid, description)
ROLE_MAPPINGS: list[tuple[str, str, str]] = [
    ("HARA_Event", "HARA", "Hazardous event item type."),
    ("SafetyGoal", "SG", "Safety goal item type."),
    ("FunctionalSafetyConcept", "FSC", "Functional safety concept item type."),
    ("FunctionalSafetyRequirement", "FSR", "Functional safety requirement item type."),
    ("ECU", "ECU", "Electronic control unit item type."),
    ("SOA_Service", "SVC", "SOA service item type."),
    ("SOA_Interface", "IFC", "SOA interface item type."),
    ("SOA_Endpoint", "EP", "SOA endpoint item type."),
    ("VLAN", "VLAN", "VLAN item type."),
    ("Controller", "CTRL", "Network controller item type."),
]

# ---------------------------------------------------------------------------
# Items: 48 synthetic nodes (30 safety + 18 SOA)
# ---------------------------------------------------------------------------
ITEM_SPECS: dict[str, list[tuple[str, str, dict[str, Any]]]] = {
    "HARA": [
        ("hara-001", "Unintended vehicle acceleration", {"AT_SEVERITY": "S3"}),
        ("hara-002", "Loss of steering assist torque", {"AT_SEVERITY": "S3"}),
        ("hara-003", "Brake request not applied", {"AT_SEVERITY": "S3"}),
        ("hara-004", "Drive torque applied while parked", {"AT_SEVERITY": "S2"}),
    ],
    "SG": [
        ("sg-001", "Avoid unintended acceleration at standstill", {"AT_ASIL": "D"}),
        ("sg-002", "Maintain steering assist or transition to safe state", {"AT_ASIL": "D"}),
        ("sg-003", "Ensure brake request is applied within fault tolerance time", {"AT_ASIL": "D"}),
        ("sg-004", "Prevent drive torque while parked", {"AT_ASIL": "C"}),
        ("sg-005", "Limit drive torque on torque sensor fault", {"AT_ASIL": "C"}),
        ("sg-006", "Warn the driver when degraded operation is active", {"AT_ASIL": "B"}),
    ],
    "FSC": [
        ("fsc-001", "Dual channel torque plausibility check", {"AT_ASIL": "D"}),
        ("fsc-002", "Redundant steering assist monitoring", {"AT_ASIL": "D"}),
        ("fsc-003", "Brake request watchdog and fallback path", {"AT_ASIL": "D"}),
        ("fsc-004", "Park interlock torque inhibit", {"AT_ASIL": "C"}),
        ("fsc-005", "Torque limit on sensor fault detection", {"AT_ASIL": "C"}),
        ("fsc-006", "Driver warning via instrument cluster", {"AT_ASIL": "B"}),
    ],
    "FSR": [
        ("fsr-001", "Detect torque command implausibility within 20 ms", {"AT_ASIL": "D"}),
        ("fsr-002", "Transition to zero torque on implausibility", {"AT_ASIL": "D", "AT_SAFE_STATE": "Zero torque output"}),
        ("fsr-003", "Monitor steering assist torque feedback", {"AT_ASIL": "D"}),
        ("fsr-004", "Verify brake request application within 50 ms", {"AT_ASIL": "D"}),
        ("fsr-005", "Provide redundant brake request path", {"AT_ASIL": "D", "AT_SAFE_STATE": "Brake torque via secondary path"}),
        ("fsr-006", "Inhibit drive torque while park signal is active", {"AT_ASIL": "C"}),
        ("fsr-007", "Limit torque to 30 percent on sensor fault", {"AT_ASIL": "C"}),
        ("fsr-008", "Request driver warning on degraded mode", {"AT_ASIL": "B"}),
        ("fsr-009", "Illuminate warning indicator until restart", {"AT_ASIL": "B"}),
        ("fsr-010", "Cut assist torque on feedback mismatch", {"AT_ASIL": "D", "AT_SAFE_STATE": "Assist torque disabled"}),
    ],
    "ECU": [
        ("ecu-001", "Powertrain Controller", {}),
        ("ecu-002", "Steering Controller", {}),
        ("ecu-003", "Brake Controller", {}),
        ("ecu-004", "Body Gateway Controller", {}),
    ],
    "SVC": [
        ("svc-001", "TorqueRequestService", {}),
        ("svc-002", "BrakeRequestService", {}),
        ("svc-003", "SteeringAngleService", {}),
    ],
    "IFC": [
        ("ifc-001", "TorqueRequestInterface", {}),
        ("ifc-002", "BrakeRequestInterface", {}),
        ("ifc-003", "SteeringAngleInterface", {}),
        ("ifc-004", "VehicleStateInterface", {}),
    ],
    "EP": [
        ("ep-001", "TorqueRequestEndpointA", {"AT_IP_SUBNET": "192.168.10.0/24"}),
        ("ep-002", "BrakeRequestEndpointA", {"AT_IP_SUBNET": "192.168.20.0/24"}),
        ("ep-003", "SteeringAngleEndpointA", {"AT_IP_SUBNET": "192.168.20.0/24"}),
        ("ep-004", "SteeringAngleEndpointB", {"AT_IP_SUBNET": "192.168.30.0/24"}),
        ("ep-005", "VehicleStateEndpointA", {"AT_IP_SUBNET": "192.168.30.0/24"}),
    ],
    "VLAN": [
        ("vlan-001", "Powertrain VLAN", {"AT_VLAN_ID": 10}),
        ("vlan-002", "Chassis VLAN", {"AT_VLAN_ID": 20}),
        ("vlan-003", "Body VLAN", {"AT_VLAN_ID": 30}),
    ],
    "CTRL": [
        ("ctrl-001", "Powertrain Network Gateway", {}),
        ("ctrl-002", "Chassis Network Gateway", {}),
        ("ctrl-003", "Body Network Gateway", {}),
    ],
}

# Exactly two items deliberately have <Binary> without <Plain> to exercise RVF warnings.
BINARY_ONLY_XIDS: tuple[str, ...] = ("sg-005", "ep-004")
RVF_BLOCK_SIZES = {"sg-005": 24, "ep-004": 32}

PLAIN_DESCRIPTION_TEMPLATES: dict[str, str] = {
    "HARA": "Hazardous event '{name}' identified during the synthetic hazard analysis.",
    "SG": "Safety goal: {name}.",
    "FSC": "Functional safety concept element addressing '{name}'.",
    "FSR": "Functional safety requirement: {name}.",
    "ECU": "Electronic control unit hosting allocated safety requirements: {name}.",
    "SVC": "SOA service '{name}' offered to vehicle-level consumers.",
    "IFC": "Interface contract for '{name}'.",
    "EP": "Service endpoint binding for '{name}'.",
    "VLAN": "Virtual LAN segment '{name}'.",
    "CTRL": "Network controller hosting '{name}'.",
}

# ---------------------------------------------------------------------------
# Parts: 49 synthetic edges
# ---------------------------------------------------------------------------
# (owner_xid, part_type_sid, def_xid, attributes)
EDGE_SPECS: list[tuple[str, str, str, dict[str, Any]]] = [
    # HARA -> SG (6)
    ("hara-001", "PT_HARA_SG", "sg-001", {}),
    ("hara-001", "PT_HARA_SG", "sg-005", {}),
    ("hara-002", "PT_HARA_SG", "sg-002", {}),
    ("hara-003", "PT_HARA_SG", "sg-003", {}),
    ("hara-003", "PT_HARA_SG", "sg-006", {}),
    ("hara-004", "PT_HARA_SG", "sg-004", {}),
    # SG -> FSC (6)
    ("sg-001", "PT_SG_FSC", "fsc-001", {}),
    ("sg-002", "PT_SG_FSC", "fsc-002", {}),
    ("sg-003", "PT_SG_FSC", "fsc-003", {}),
    ("sg-004", "PT_SG_FSC", "fsc-004", {}),
    ("sg-005", "PT_SG_FSC", "fsc-005", {}),
    ("sg-006", "PT_SG_FSC", "fsc-006", {}),
    # FSC -> FSR (10)
    ("fsc-001", "PT_FSC_FSR", "fsr-001", {}),
    ("fsc-001", "PT_FSC_FSR", "fsr-002", {}),
    ("fsc-002", "PT_FSC_FSR", "fsr-003", {}),
    ("fsc-002", "PT_FSC_FSR", "fsr-010", {}),
    ("fsc-003", "PT_FSC_FSR", "fsr-004", {}),
    ("fsc-003", "PT_FSC_FSR", "fsr-005", {}),
    ("fsc-004", "PT_FSC_FSR", "fsr-006", {}),
    ("fsc-005", "PT_FSC_FSR", "fsr-007", {}),
    ("fsc-006", "PT_FSC_FSR", "fsr-008", {}),
    ("fsc-006", "PT_FSC_FSR", "fsr-009", {}),
    # FSR -> ECU (10)
    ("fsr-001", "PT_FSR_ECU", "ecu-001", {"AT_ASIL": "D"}),
    ("fsr-002", "PT_FSR_ECU", "ecu-001", {"AT_ASIL": "D"}),
    ("fsr-003", "PT_FSR_ECU", "ecu-002", {"AT_ASIL": "D"}),
    ("fsr-004", "PT_FSR_ECU", "ecu-003", {"AT_ASIL": "D"}),
    ("fsr-005", "PT_FSR_ECU", "ecu-003", {"AT_ASIL": "D"}),
    ("fsr-006", "PT_FSR_ECU", "ecu-001", {"AT_ASIL": "C"}),
    ("fsr-007", "PT_FSR_ECU", "ecu-001", {"AT_ASIL": "C"}),
    ("fsr-008", "PT_FSR_ECU", "ecu-004", {"AT_ASIL": "B"}),
    ("fsr-009", "PT_FSR_ECU", "ecu-004", {"AT_ASIL": "B"}),
    ("fsr-010", "PT_FSR_ECU", "ecu-002", {"AT_ASIL": "D"}),
    # SVC -> IFC (4)
    ("svc-001", "PT_SVC_IFC", "ifc-001", {}),
    ("svc-001", "PT_SVC_IFC", "ifc-004", {}),
    ("svc-002", "PT_SVC_IFC", "ifc-002", {}),
    ("svc-003", "PT_SVC_IFC", "ifc-003", {}),
    # IFC -> EP (5)
    ("ifc-001", "PT_IFC_EP", "ep-001", {}),
    ("ifc-002", "PT_IFC_EP", "ep-002", {}),
    ("ifc-003", "PT_IFC_EP", "ep-003", {}),
    ("ifc-003", "PT_IFC_EP", "ep-004", {}),
    ("ifc-004", "PT_IFC_EP", "ep-005", {}),
    # EP -> VLAN (5)
    ("ep-001", "PT_EP_VLAN", "vlan-001", {}),
    ("ep-002", "PT_EP_VLAN", "vlan-002", {}),
    ("ep-003", "PT_EP_VLAN", "vlan-002", {}),
    ("ep-004", "PT_EP_VLAN", "vlan-002", {}),
    ("ep-005", "PT_EP_VLAN", "vlan-003", {}),
    # VLAN -> CTRL (3)
    ("vlan-001", "PT_VLAN_CTRL", "ctrl-001", {}),
    ("vlan-002", "PT_VLAN_CTRL", "ctrl-002", {}),
    ("vlan-003", "PT_VLAN_CTRL", "ctrl-003", {}),
]


def _fake_rvf_binary(xid: str) -> bytes:
    """Deterministic synthetic placeholder payload (not a real rich-text document)."""
    size = RVF_BLOCK_SIZES[xid]
    digest = hashlib.sha256(f"{FIXTURE_NAME}:rvf:{xid}".encode("utf-8")).digest()
    payload = b"SYNTH-RVF\x01" + f"{xid}\x00".encode("ascii") + digest
    return (payload * ((size // len(payload)) + 1))[:size]


def _type_name_map() -> dict[str, str]:
    return {sid: name for sid, name, _, _ in ITEM_TYPES}


def _build_records() -> dict[str, Any]:
    """Assemble all fixture records and validate referential integrity in memory."""
    type_names = _type_name_map()
    type_library = {sid: lib for sid, _, lib, _ in ITEM_TYPES}
    part_types = {pt[0]: pt for pt in PART_TYPES}

    ws_id = _uid("workspace")
    lib_ids = {key: _uid(f"library/{key}") for key, _, _ in LIBRARIES}

    items: list[dict[str, Any]] = []
    item_by_xid: dict[str, dict[str, Any]] = {}
    for type_sid, specs in ITEM_SPECS.items():
        for xid, name, attrs in specs:
            external_xid = f"xid-{xid}"
            is_binary = xid in BINARY_ONLY_XIDS
            if xid in BINARY_ONLY_XIDS:
                desc_format = "rvf_binary"
                desc_plain = None
                desc_raw_ref = f"rvf/{external_xid}.rvf.b64"
            else:
                desc_format = "plain"
                desc_plain = PLAIN_DESCRIPTION_TEMPLATES[type_sid].format(name=name)
                desc_raw_ref = None
            record = {
                "id": _uid(f"item/{external_xid}"),
                "lineage_id": _uid(f"lineage/{external_xid}"),
                "external_xid": external_xid,
                "xid": xid,
                "item_type_sid": type_sid,
                "library_id": lib_ids[type_library[type_sid]],
                "library_key": type_library[type_sid],
                "name": name,
                "version_label": "1",
                "version_num": 1,
                "status": "Released",
                "attributes": attrs,
                "desc_format": desc_format,
                "desc_plain": desc_plain,
                "desc_raw_ref": desc_raw_ref,
            }
            items.append(record)
            item_by_xid[xid] = record

    parts: list[dict[str, Any]] = []
    sort_counters: dict[tuple[str, str], int] = {}
    for index, (owner_xid, part_type_sid, def_xid, attrs) in enumerate(EDGE_SPECS, start=1):
        owner = item_by_xid[owner_xid]
        target = item_by_xid[def_xid]
        pt = part_types[part_type_sid]
        assert owner["item_type_sid"] == pt[2], f"{owner_xid} is not a valid owner for {part_type_sid}"
        assert target["item_type_sid"] == pt[3], f"{def_xid} is not a valid target for {part_type_sid}"
        counter_key = (owner_xid, part_type_sid)
        sort_order = sort_counters.get(counter_key, 0)
        sort_counters[counter_key] = sort_order + 1
        parts.append(
            {
                "id": _uid(f"part/{index:03d}"),
                "external_xid": f"xid-part-{index:03d}",
                "part_type_sid": part_type_sid,
                "owner_xid": owner_xid,
                "def_xid": def_xid,
                "owner_item_id": owner["id"],
                "def_item_id": target["id"],
                "part_name": None,
                "sort_order": sort_order,
                "attributes": attrs,
            }
        )

    rvf_xids = [record["external_xid"] for record in items if record["desc_format"] == "rvf_binary"]
    assert rvf_xids == [f"xid-{x}" for x in BINARY_ONLY_XIDS], rvf_xids

    return {
        "workspace": {
            "id": ws_id,
            "name": WORKSPACE_NAME,
            "source_type": "sqlite",
            "schema_version": "1",
            "metadata_json": {
                "fixture": FIXTURE_NAME,
                "exportDate": EXPORT_TS,
                "schemaVersion": "1",
            },
        },
        "libraries": [
            {
                "id": lib_ids[key],
                "key": key,
                "name": name,
                "description": description,
            }
            for key, name, description in LIBRARIES
        ],
        "obj_types": [
            {
                "id": _uid(f"meta/obj_type/{sid}"),
                "sid": sid,
                "name": name,
                "description": description,
            }
            for sid, name, description in OBJ_TYPES
        ],
        "item_types": [
            {
                "id": _uid(f"meta/item_type/{sid}"),
                "sid": sid,
                "name": name,
                "library_key": lib_key,
                "description_plain": description,
            }
            for sid, name, lib_key, description in ITEM_TYPES
        ],
        "part_types": [
            {
                "id": _uid(f"meta/part_type/{sid}"),
                "sid": sid,
                "name": name,
                "owner_item_type_sid": owner,
                "def_obj_type_sid": def_sid,
                "multiplicity": multiplicity,
                "is_reference": is_reference,
                "description_plain": description,
            }
            for sid, name, owner, def_sid, multiplicity, is_reference, description in PART_TYPES
        ],
        "attribute_types": [
            {
                "id": _uid(f"meta/attribute_type/{sid}"),
                "sid": sid,
                "name": name,
                "data_type": data_type,
                "enum_values": enum_values,
                "default_value": default_value,
                "is_multivalue": is_multivalue,
                "unit": unit,
                "description_plain": description,
            }
            for sid, name, data_type, enum_values, default_value, is_multivalue, unit, description
            in ATTRIBUTE_TYPES
        ],
        "type_attributes": [
            {
                "id": _uid(f"meta/type_attribute/{bind_type}/{owner_sid}/{attr_sid}"),
                "bind_type": bind_type,
                "owner_type_sid": owner_sid,
                "attribute_type_sid": attr_sid,
                "is_required": is_required,
                "is_primary": is_primary,
                "sort_order": sort_order,
            }
            for bind_type, owner_sid, attr_sid, is_required, is_primary, sort_order
            in TYPE_ATTRIBUTE_BINDINGS
        ],
        "role_mappings": [
            {
                "id": _uid(f"role_mapping/{logical_role}"),
                "logical_role": logical_role,
                "target_sid": target_sid,
                "description": description,
            }
            for logical_role, target_sid, description in ROLE_MAPPINGS
        ],
        "items": items,
        "parts": parts,
        "type_names": type_names,
        "part_types_by_sid": part_types,
    }


# ---------------------------------------------------------------------------
# XML (ModelExchange) generation
# ---------------------------------------------------------------------------
def _build_xml(records: dict[str, Any]) -> bytes:
    root = ET.Element(
        "ModelExchange",
        {"version": "1.0", "generator": "webtest-synthetic-fixture"},
    )

    info = ET.SubElement(root, "Info")
    ET.SubElement(info, "Name").text = WORKSPACE_NAME
    ET.SubElement(info, "ExportDate").text = EXPORT_TS
    export_config = ET.SubElement(info, "ExportConfig")
    ET.SubElement(export_config, "IncludePlainDescriptionsValue").text = "True"
    ET.SubElement(export_config, "IncludeBinaryDescriptionsValue").text = "True"
    ET.SubElement(export_config, "IncludePartsValue").text = "True"
    ET.SubElement(export_config, "IncludeMetaModelValue").text = "True"

    meta = ET.SubElement(root, "Meta")
    obj_types_el = ET.SubElement(meta, "ObjTypes")
    for entry in records["obj_types"]:
        ET.SubElement(
            obj_types_el,
            "ObjType",
            {"sid": entry["sid"], "name": entry["name"], "description": entry["description"]},
        )
    item_types_el = ET.SubElement(meta, "ItemTypes")
    for entry in records["item_types"]:
        ET.SubElement(
            item_types_el,
            "ItemType",
            {
                "sid": entry["sid"],
                "name": entry["name"],
                "description": entry["description_plain"],
            },
        )
    part_types_el = ET.SubElement(meta, "PartTypes")
    for entry in records["part_types"]:
        ET.SubElement(
            part_types_el,
            "PartType",
            {
                "sid": entry["sid"],
                "name": entry["name"],
                "ownerTypeSid": entry["owner_item_type_sid"],
                "defObjTypeSid": entry["def_obj_type_sid"],
                "multiplicity": entry["multiplicity"],
                "isReference": "true" if entry["is_reference"] else "false",
                "description": entry["description_plain"],
            },
        )
    attribute_types_el = ET.SubElement(meta, "AttributeTypes")
    for entry in records["attribute_types"]:
        attrib = {
            "sid": entry["sid"],
            "name": entry["name"],
            "dataType": entry["data_type"],
            "isMultivalue": "true" if entry["is_multivalue"] else "false",
            "description": entry["description_plain"],
        }
        if entry["unit"] is not None:
            attrib["unit"] = entry["unit"]
        if entry["default_value"] is not None:
            attrib["defaultValue"] = str(entry["default_value"])
        attr_el = ET.SubElement(attribute_types_el, "AttributeType", attrib)
        if entry["enum_values"]:
            enum_el = ET.SubElement(attr_el, "EnumValues")
            for value in entry["enum_values"]:
                ET.SubElement(enum_el, "EnumValue").text = value

    items_el = ET.SubElement(root, "Items")
    parts_by_owner: dict[str, list[dict[str, Any]]] = {}
    for part in records["parts"]:
        parts_by_owner.setdefault(part["owner_xid"], []).append(part)
    external_xid_by_xid = {item["xid"]: item["external_xid"] for item in records["items"]}

    for item in records["items"]:
        item_el = ET.SubElement(
            items_el,
            "Item",
            {
                "xid": item["external_xid"],
                "typeSid": item["item_type_sid"],
                "name": item["name"],
                "version": item["version_label"],
                "versionNum": str(item["version_num"]),
                "status": item["status"],
                "isLatest": "true",
                "library": item["library_key"],
            },
        )
        description_el = ET.SubElement(item_el, "Description")
        if item["desc_format"] == "rvf_binary":
            payload = base64.b64encode(_fake_rvf_binary(item["xid"])).decode("ascii")
            ET.SubElement(description_el, "Binary", {"encoding": "base64"}).text = payload
        else:
            ET.SubElement(description_el, "Plain").text = item["desc_plain"]

        if item["attributes"]:
            attrs_el = ET.SubElement(item_el, "Attributes")
            for key, value in item["attributes"].items():
                ET.SubElement(
                    attrs_el,
                    "Attribute",
                    {"sid": key, "value": value if isinstance(value, str) else json.dumps(value)},
                )

        owner_parts = parts_by_owner.get(item["xid"], [])
        if owner_parts:
            parts_el = ET.SubElement(item_el, "Parts")
            for part in owner_parts:
                part_el = ET.SubElement(
                    parts_el,
                    "Part",
                    {
                        "xid": part["external_xid"],
                        "partTypeSid": part["part_type_sid"],
                        "defXid": external_xid_by_xid[part["def_xid"]],
                        "sortOrder": str(part["sort_order"]),
                    },
                )
                if part["attributes"]:
                    part_attrs_el = ET.SubElement(part_el, "Attributes")
                    for key, value in part["attributes"].items():
                        ET.SubElement(
                            part_attrs_el,
                            "Attribute",
                            {
                                "sid": key,
                                "value": value if isinstance(value, str) else json.dumps(value),
                            },
                        )

    tree = ET.ElementTree(root)
    ET.indent(tree, space="  ")
    body = ET.tostring(root, encoding="unicode")
    return ('<?xml version="1.0" encoding="UTF-8"?>\n' + body + "\n").encode("utf-8")


# ---------------------------------------------------------------------------
# SQLite snapshot (canonical schema, mirrors the ORM column set)
# ---------------------------------------------------------------------------
SCHEMA_DDL = """
CREATE TABLE workspaces (
    id CHAR(32) NOT NULL PRIMARY KEY,
    name VARCHAR(200) NOT NULL,
    source_type VARCHAR(32) NOT NULL DEFAULT 'native',
    schema_version VARCHAR(50) NOT NULL DEFAULT '1',
    metadata_json JSON,
    created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE meta_obj_types (
    id CHAR(32) NOT NULL PRIMARY KEY,
    workspace_id CHAR(32) NOT NULL REFERENCES workspaces(id) ON DELETE CASCADE,
    sid VARCHAR(128) NOT NULL,
    name VARCHAR(200) NOT NULL,
    description TEXT,
    UNIQUE (workspace_id, sid)
);
CREATE TABLE meta_item_types (
    id CHAR(32) NOT NULL PRIMARY KEY,
    workspace_id CHAR(32) NOT NULL REFERENCES workspaces(id) ON DELETE CASCADE,
    sid VARCHAR(128) NOT NULL,
    name VARCHAR(200) NOT NULL,
    parent_sid VARCHAR(128),
    abstract BOOLEAN NOT NULL DEFAULT 0,
    default_view_id CHAR(32),
    icon VARCHAR(100),
    description_plain TEXT,
    UNIQUE (workspace_id, sid),
    FOREIGN KEY (workspace_id, parent_sid)
        REFERENCES meta_item_types (workspace_id, sid) ON DELETE CASCADE
);
CREATE TABLE meta_part_types (
    id CHAR(32) NOT NULL PRIMARY KEY,
    workspace_id CHAR(32) NOT NULL REFERENCES workspaces(id) ON DELETE CASCADE,
    sid VARCHAR(128) NOT NULL,
    name VARCHAR(200) NOT NULL,
    owner_item_type_sid VARCHAR(128) NOT NULL,
    def_obj_type_sid VARCHAR(128) NOT NULL,
    multiplicity VARCHAR(32) NOT NULL DEFAULT '0..*',
    is_reference BOOLEAN NOT NULL DEFAULT 0,
    description_plain TEXT,
    UNIQUE (workspace_id, sid),
    FOREIGN KEY (workspace_id, owner_item_type_sid)
        REFERENCES meta_item_types (workspace_id, sid) ON DELETE RESTRICT,
    FOREIGN KEY (workspace_id, def_obj_type_sid)
        REFERENCES meta_obj_types (workspace_id, sid) ON DELETE RESTRICT
);
CREATE TABLE meta_attribute_types (
    id CHAR(32) NOT NULL PRIMARY KEY,
    workspace_id CHAR(32) NOT NULL REFERENCES workspaces(id) ON DELETE CASCADE,
    sid VARCHAR(128) NOT NULL,
    name VARCHAR(200) NOT NULL,
    data_type VARCHAR(32) NOT NULL DEFAULT 'string',
    enum_values JSON,
    default_value JSON,
    is_multivalue BOOLEAN NOT NULL DEFAULT 0,
    unit VARCHAR(50),
    description_plain TEXT,
    UNIQUE (workspace_id, sid)
);
CREATE TABLE meta_type_attributes (
    id CHAR(32) NOT NULL PRIMARY KEY,
    workspace_id CHAR(32) NOT NULL REFERENCES workspaces(id) ON DELETE CASCADE,
    bind_type VARCHAR(32) NOT NULL,
    owner_type_sid VARCHAR(128) NOT NULL,
    attribute_type_sid VARCHAR(128) NOT NULL,
    is_required BOOLEAN NOT NULL DEFAULT 0,
    is_primary BOOLEAN NOT NULL DEFAULT 0,
    sort_order INTEGER NOT NULL DEFAULT 0,
    UNIQUE (workspace_id, bind_type, owner_type_sid, attribute_type_sid),
    FOREIGN KEY (workspace_id, attribute_type_sid)
        REFERENCES meta_attribute_types (workspace_id, sid) ON DELETE CASCADE
);
CREATE TABLE role_mappings (
    id CHAR(32) NOT NULL PRIMARY KEY,
    workspace_id CHAR(32) NOT NULL REFERENCES workspaces(id) ON DELETE CASCADE,
    logical_role VARCHAR(100) NOT NULL,
    target_sid VARCHAR(128) NOT NULL,
    description TEXT,
    created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    UNIQUE (workspace_id, logical_role)
);
CREATE TABLE libraries (
    id CHAR(32) NOT NULL PRIMARY KEY,
    workspace_id CHAR(32) NOT NULL REFERENCES workspaces(id) ON DELETE CASCADE,
    parent_id CHAR(32) REFERENCES libraries(id) ON DELETE CASCADE,
    name VARCHAR(200) NOT NULL,
    inherit_acl BOOLEAN NOT NULL DEFAULT 1,
    description TEXT,
    created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE items (
    id CHAR(32) NOT NULL PRIMARY KEY,
    workspace_id CHAR(32) NOT NULL REFERENCES workspaces(id) ON DELETE CASCADE,
    external_xid VARCHAR(128) NOT NULL,
    lineage_id CHAR(32) NOT NULL,
    item_type_sid VARCHAR(128) NOT NULL,
    library_id CHAR(32) REFERENCES libraries(id) ON DELETE SET NULL,
    name VARCHAR(300) NOT NULL DEFAULT '',
    version_label VARCHAR(64) NOT NULL DEFAULT '1',
    version_num INTEGER NOT NULL DEFAULT 1,
    is_latest BOOLEAN NOT NULL DEFAULT 1,
    status VARCHAR(32) NOT NULL DEFAULT 'InWork',
    is_frozen BOOLEAN NOT NULL DEFAULT 0,
    attributes JSON NOT NULL DEFAULT '{}',
    desc_format VARCHAR(32) NOT NULL DEFAULT 'none',
    desc_plain TEXT,
    desc_raw_ref VARCHAR(500),
    owner_user_id CHAR(32),
    created_by CHAR(32),
    created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    UNIQUE (workspace_id, external_xid),
    UNIQUE (lineage_id, version_num),
    FOREIGN KEY (workspace_id, item_type_sid)
        REFERENCES meta_item_types (workspace_id, sid) ON DELETE RESTRICT
);
CREATE UNIQUE INDEX uq_items_lineage_latest ON items (lineage_id) WHERE is_latest = 1;
CREATE TABLE parts (
    id CHAR(32) NOT NULL PRIMARY KEY,
    workspace_id CHAR(32) NOT NULL REFERENCES workspaces(id) ON DELETE CASCADE,
    external_xid VARCHAR(128),
    part_type_sid VARCHAR(128) NOT NULL,
    owner_item_id CHAR(32) NOT NULL REFERENCES items(id) ON DELETE CASCADE,
    def_item_id CHAR(32) REFERENCES items(id) ON DELETE SET NULL,
    part_name VARCHAR(300),
    sort_order INTEGER NOT NULL DEFAULT 0,
    attributes JSON NOT NULL DEFAULT '{}',
    created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    UNIQUE (workspace_id, external_xid),
    FOREIGN KEY (workspace_id, part_type_sid)
        REFERENCES meta_part_types (workspace_id, sid) ON DELETE RESTRICT
);
"""

SNAPSHOT_TABLES = (
    "workspaces",
    "meta_obj_types",
    "meta_item_types",
    "meta_part_types",
    "meta_attribute_types",
    "meta_type_attributes",
    "role_mappings",
    "libraries",
    "items",
    "parts",
)


def _json_text(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


def _write_sqlite(records: dict[str, Any], path: Path) -> None:
    if path.exists():
        path.unlink()
    conn = sqlite3.connect(path)
    try:
        conn.execute("PRAGMA foreign_keys = ON")
        conn.executescript(SCHEMA_DDL)

        ws = records["workspace"]
        conn.execute(
            "INSERT INTO workspaces (id, name, source_type, schema_version, metadata_json, created_at) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            (
                ws["id"],
                ws["name"],
                ws["source_type"],
                ws["schema_version"],
                _json_text(ws["metadata_json"]),
                SQL_TS,
            ),
        )
        ws_id = ws["id"]

        conn.executemany(
            "INSERT INTO meta_obj_types (id, workspace_id, sid, name, description) VALUES (?, ?, ?, ?, ?)",
            [(e["id"], ws_id, e["sid"], e["name"], e["description"]) for e in records["obj_types"]],
        )
        conn.executemany(
            "INSERT INTO meta_item_types "
            "(id, workspace_id, sid, name, parent_sid, abstract, default_view_id, icon, description_plain) "
            "VALUES (?, ?, ?, ?, NULL, 0, NULL, NULL, ?)",
            [
                (e["id"], ws_id, e["sid"], e["name"], e["description_plain"])
                for e in records["item_types"]
            ],
        )
        conn.executemany(
            "INSERT INTO meta_part_types "
            "(id, workspace_id, sid, name, owner_item_type_sid, def_obj_type_sid, multiplicity, "
            "is_reference, description_plain) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            [
                (
                    e["id"],
                    ws_id,
                    e["sid"],
                    e["name"],
                    e["owner_item_type_sid"],
                    e["def_obj_type_sid"],
                    e["multiplicity"],
                    1 if e["is_reference"] else 0,
                    e["description_plain"],
                )
                for e in records["part_types"]
            ],
        )
        conn.executemany(
            "INSERT INTO meta_attribute_types "
            "(id, workspace_id, sid, name, data_type, enum_values, default_value, is_multivalue, "
            "unit, description_plain) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            [
                (
                    e["id"],
                    ws_id,
                    e["sid"],
                    e["name"],
                    e["data_type"],
                    _json_text(e["enum_values"]) if e["enum_values"] is not None else None,
                    _json_text(e["default_value"]) if e["default_value"] is not None else None,
                    1 if e["is_multivalue"] else 0,
                    e["unit"],
                    e["description_plain"],
                )
                for e in records["attribute_types"]
            ],
        )
        conn.executemany(
            "INSERT INTO meta_type_attributes "
            "(id, workspace_id, bind_type, owner_type_sid, attribute_type_sid, is_required, "
            "is_primary, sort_order) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            [
                (
                    e["id"],
                    ws_id,
                    e["bind_type"],
                    e["owner_type_sid"],
                    e["attribute_type_sid"],
                    1 if e["is_required"] else 0,
                    1 if e["is_primary"] else 0,
                    e["sort_order"],
                )
                for e in records["type_attributes"]
            ],
        )
        conn.executemany(
            "INSERT INTO role_mappings "
            "(id, workspace_id, logical_role, target_sid, description, created_at, updated_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?)",
            [
                (
                    e["id"],
                    ws_id,
                    e["logical_role"],
                    e["target_sid"],
                    e["description"],
                    SQL_TS,
                    SQL_TS,
                )
                for e in records["role_mappings"]
            ],
        )
        conn.executemany(
            "INSERT INTO libraries (id, workspace_id, parent_id, name, inherit_acl, description, created_at) "
            "VALUES (?, ?, NULL, ?, 1, ?, ?)",
            [(e["id"], ws_id, e["name"], e["description"], SQL_TS) for e in records["libraries"]],
        )
        conn.executemany(
            "INSERT INTO items "
            "(id, workspace_id, external_xid, lineage_id, item_type_sid, library_id, name, "
            "version_label, version_num, is_latest, status, is_frozen, attributes, desc_format, "
            "desc_plain, desc_raw_ref, owner_user_id, created_by, created_at, updated_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 1, ?, 1, ?, ?, ?, ?, NULL, NULL, ?, ?)",
            [
                (
                    e["id"],
                    ws_id,
                    e["external_xid"],
                    e["lineage_id"],
                    e["item_type_sid"],
                    e["library_id"],
                    e["name"],
                    e["version_label"],
                    e["version_num"],
                    e["status"],
                    _json_text(e["attributes"]),
                    e["desc_format"],
                    e["desc_plain"],
                    e["desc_raw_ref"],
                    SQL_TS,
                    SQL_TS,
                )
                for e in records["items"]
            ],
        )
        conn.executemany(
            "INSERT INTO parts "
            "(id, workspace_id, external_xid, part_type_sid, owner_item_id, def_item_id, "
            "part_name, sort_order, attributes, created_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            [
                (
                    e["id"],
                    ws_id,
                    e["external_xid"],
                    e["part_type_sid"],
                    e["owner_item_id"],
                    e["def_item_id"],
                    e["part_name"],
                    e["sort_order"],
                    _json_text(e["attributes"]),
                    SQL_TS,
                )
                for e in records["parts"]
            ],
        )

        violations = conn.execute("PRAGMA foreign_key_check").fetchall()
        if violations:
            raise RuntimeError(f"foreign key violations in fixture snapshot: {violations[:5]}")
        conn.commit()
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# roles.json + manifest.json + de-identification guard
# ---------------------------------------------------------------------------
# SHA-256 of lower-case tokens that must never appear in the generated fixture
# (legacy product names and real vendor names).  Hashes only, so the public
# repository does not repeat those words.
_FORBIDDEN_TOKEN_HASHES = frozenset(
    {
        # computed offline; regenerate with tools if the list changes
        "74c83db3a468bf3726fd9c9d0257113fe51ec3c4f21acca63d60a0bbf1846427",
        "a5e1a766fd11fbe8eca10e5ea2d48ada0dd091e10a723b84dcc57ee26ac24a46",
        "f2f73ff1317cdab2ff4382b3447f32111796dee7183876ffa4bf2e0bcbb72698",
        "d137d651d5dae16ada95552ec98548ca844c17cac6cecaabdd5b2769846a374c",
        "a3eb94753e1d083155f1409be0f3130ef59f3f05c87e90fca18337cd8ea0b199",
        "750cd41bcf6a6d87c11c4ec0fd94943054bd29828fca6da31444356d4f4945ac",
        "d5eb060f14267c0e3f4869ec153224cbdddeadd39f984ac5948294cf6e1be9cd",
        "fc05e39a944e4a30cb8245cc4a07f3dc33976fa7cea2338cc581848d0bf71e6c",
        "def799ba74f4c07f9d578b8d6f7460ee922e8e82456444b2f028bee2f5e0d626",
        "2648cf6059e36d472a790c00661e0c2f7e12e36e0e7b74de80092498add95234",
        "2e164f58ca56e49bcf2d708a7020c959f0b0729aa8effed0b17d36152c8e94ce",
        "bdc4b8d5693804034f4c52e3c9098f33031e1f514c177bb03f898c3a4c232415",
        "c9a19b5ab6a7f7dbc870c590582418898b6107e6f1e1844aef5647c70f27c98d",
        "b0d51c58c8b9c1f458fadf16c7d375630ef51da4df81915893b05c0fa4ed8bc6",
        "0600c79833cc723f51a26a1c39b46fcc6bb909a6db9b8c9a3885469f8aaa3fc2",
        "ad21acb889da17fe038f780b19e02f0110bbcba66f3248f4912d9f6539919c8f",
        "2875f5b176489e36d4ffc483781ba9827a82c1fad75c42be9c0bf8f6d53c1293",
        "a230f0be704ab89a889f6528e221ac746b9e5b51fdd1628dc562ea41fd4d222c",
        "30e363d3e8c59f2c1319f8d73d48e3ad26db5e087951a4d7ab809c6f5401aea8",
        "d9d771df57e86d113220244726d7c795611a3583075927d292a4b159b24a5e4d",
        "aa59343f9ebb354fb5cdff10eae7fa725a0b1e2ef6b8ea360d95873fa28df8a9",
        "337b8d2c1e132acd75171f1acf0e73b20bc9541720d5003813f59ef0ad51f86f",
        "27df9ed9a477af0fcfe369c8ef3474a75cebf357d8b421ca40f1de6cfd4cbb06",
        "917ebb3396b2ff2e27b75e3fe421b1edc07b998f74350472f3abc5c6620a68db",
        "7358bd4ec877e1b622397ab4f9706b76680348a2886bfc0a675ed0555085d0ea",
        "b81c8201acfc7639be3bd3d7f875ba5ca76e422fa2163cec9dace50662b637a7",
        "9c8ae69b84f21a2e46df9edf0063a697afec050188ff2884ddc8ab32b5e58c43",
        "047364b9be67f665eca384b8061d688b8642a8b47b3de35c22a012ed6fe69242",
        "5388bc10736a0eff09be2ab9c8369a9c1cd14ef7916dafe4e177da6903aefdec",
    }
)


def _assert_deidentified(texts: Iterable[str]) -> None:
    """Fail generation if any generated text contains a forbidden vendor/product token."""
    token_re = re.compile(r"[A-Za-z0-9]+")
    for text in texts:
        if not text:
            continue
        for token in token_re.findall(text.lower()):
            digest = hashlib.sha256(token.encode("utf-8")).hexdigest()
            if digest in _FORBIDDEN_TOKEN_HASHES:
                raise ValueError("generated fixture contains a forbidden proprietary token")


def _build_roles_json() -> dict[str, Any]:
    return {
        "profile": FIXTURE_NAME,
        "description": "Role mapping profile for the fully synthetic demo workspace.",
        "roles": [
            {
                "logical_role": logical_role,
                "target_sid": target_sid,
                "description": description,
            }
            for logical_role, target_sid, description in ROLE_MAPPINGS
        ],
    }


def _build_manifest(records: dict[str, Any], *, include_sqlite: bool, include_xml: bool) -> dict[str, Any]:
    items = records["items"]
    parts = records["parts"]
    part_counts: dict[str, int] = {}
    for part in parts:
        part_counts[part["part_type_sid"]] = part_counts.get(part["part_type_sid"], 0) + 1
    item_counts: dict[str, int] = {}
    for type_sid, specs in ITEM_SPECS.items():
        item_counts[type_sid] = len(specs)

    files = ["roles.json", "manifest.json"]
    if include_xml:
        files.insert(0, "model_exchange_demo.xml")
    if include_sqlite:
        files.append("synthetic_demo.sqlite")

    return {
        "fixture": FIXTURE_NAME,
        "schema_version": "1",
        "deidentified": True,
        "workspace": {
            "name": WORKSPACE_NAME,
            "source_type": records["workspace"]["source_type"],
        },
        "counts": {
            "obj_types": len(records["obj_types"]),
            "item_types": len(records["item_types"]),
            "part_types": len(records["part_types"]),
            "attribute_types": len(records["attribute_types"]),
            "type_attribute_bindings": len(records["type_attributes"]),
            "role_mappings": len(records["role_mappings"]),
            "libraries": len(records["libraries"]),
            "items": len(items),
            "parts": len(parts),
            "items_desc_plain": sum(1 for i in items if i["desc_format"] == "plain"),
            "items_desc_rvf_binary": sum(1 for i in items if i["desc_format"] == "rvf_binary"),
        },
        "items_by_type": item_counts,
        "parts_by_type": part_counts,
        "rvf_binary_only_xids": [i["external_xid"] for i in items if i["desc_format"] == "rvf_binary"],
        "chains": {
            "safety": ["HARA", "SG", "FSC", "FSR", "ECU"],
            "soa": ["SVC", "IFC", "EP", "VLAN", "CTRL"],
        },
        "files": files,
    }


def generate(out_dir: Path, *, write_sqlite: bool = True, write_xml: bool = True) -> dict[str, Any]:
    """Generate fixtures into *out_dir*; returns the manifest dict."""
    out_dir.mkdir(parents=True, exist_ok=True)
    records = _build_records()

    xml_bytes = _build_xml(records) if write_xml else None
    roles = _build_roles_json()
    manifest = _build_manifest(records, include_sqlite=write_sqlite, include_xml=write_xml)

    # De-identification guard over every text field that ends up in the fixtures.
    texts: list[str] = []
    for ws in (records["workspace"],):
        texts.append(ws["name"])
    for entry in records["libraries"]:
        texts.extend([entry["key"], entry["name"], entry["description"]])
    for entry in records["items"]:
        texts.extend([entry["external_xid"], entry["name"], entry["desc_plain"] or ""])
        texts.extend(str(value) for value in entry["attributes"].values())
    for entry in records["obj_types"] + records["item_types"] + records["part_types"]:
        texts.append(entry["name"])
        texts.append(entry.get("description") or entry.get("description_plain") or "")
    for entry in records["attribute_types"]:
        texts.append(entry["name"])
        texts.extend(entry["enum_values"] or [])
    if xml_bytes is not None:
        texts.append(xml_bytes.decode("utf-8"))
    texts.append(json.dumps(roles, ensure_ascii=False))
    _assert_deidentified(texts)

    if xml_bytes is not None:
        (out_dir / "model_exchange_demo.xml").write_bytes(xml_bytes)
    (out_dir / "roles.json").write_text(
        json.dumps(roles, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n"
    )
    if write_sqlite:
        _write_sqlite(records, out_dir / "synthetic_demo.sqlite")
    (out_dir / "manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n"
    )
    return manifest


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument(
        "--out-dir",
        type=Path,
        default=Path(__file__).resolve().parent,
        help="Directory to write generated fixtures into (default: script directory).",
    )
    parser.add_argument("--no-sqlite", action="store_true", help="Skip the SQLite snapshot.")
    parser.add_argument("--no-xml", action="store_true", help="Skip the ModelExchange XML sample.")
    args = parser.parse_args(argv)

    manifest = generate(args.out_dir, write_sqlite=not args.no_sqlite, write_xml=not args.no_xml)
    counts = manifest["counts"]
    print(
        f"[synthetic_demo] wrote {', '.join(manifest['files'])} to {args.out_dir} | "
        f"items={counts['items']} parts={counts['parts']} "
        f"rvf_binary={counts['items_desc_rvf_binary']}"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
