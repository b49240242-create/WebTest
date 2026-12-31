# synthetic_demo 脱敏合成夹具

本目录是 **TASK-005** 的产物：一套完全虚构、可重复生成的演示数据，供导入器、追溯引擎、一致性检查与前端联调直接引用。
所有名称、编号、描述、IP 网段与二进制块均为脚本合成，**不含任何真实公司名、真实人名、真实项目数据或专有产品名**。

## 文件说明

| 文件 | 是否入库 | 说明 |
| --- | --- | --- |
| `generate_synthetic_demo.py` | 是 | 唯一数据源（仅标准库、确定性生成） |
| `model_exchange_demo.xml` | 是 | `<ModelExchange>` 样例（元模型 + 48 个 Item + 49 条 Part） |
| `roles.json` | 是 | Role Mapping Profile（10 个逻辑角色 → 当前 SID） |
| `manifest.json` | 是 | 生成结果的计数与不变量，测试直接对照 |
| `synthetic_demo.sqlite` | 否（被 `.gitignore` 忽略） | 由脚本按需生成的 SQLite 快照，别名/表结构与大库 ORM 对齐 |

## 重新生成

```bash
python fixtures/synthetic_demo/generate_synthetic_demo.py
# 指定输出目录（测试用）
python fixtures/synthetic_demo/generate_synthetic_demo.py --out-dir /tmp/synthetic_demo
```

脚本是确定性的：`uuid5` 生成主键、固定时间戳 `2026-01-01`，重复运行得到完全一致的 XML / JSON / SQLite 内容。
生成前会做一次去标识化守卫（对输出文本做小写分词并比对哈希黑名单），命中即抛错中止。

## 数据规模

- 元模型：10 个 ObjType、10 个 ItemType、8 个 PartType、5 个 AttributeType、8 条类型-属性绑定、10 条角色映射。
- Library：`Safety Library`（功能安全域）、`SOA Library`（SOA / 网络域）。
- Item：共 **48** 个，全部 `version_num=1`、`status=Released`、`is_latest=true`。
  - 功能安全链：HARA 4 → SG 6 → FSC 6 → FSR 10 → ECU 4（共 30 个）。
  - SOA / 网络链：SVC 3 → IFC 4 → EP 5 → VLAN 3 → CTRL 3（共 18 个）。
- Part：共 **49** 条有向边，严格按 `owner_item_type → def_obj_type` 匹配 PartType（脚本内断言）。

### 链路与 PartType

| 链路 | 边（owner → def） | PartType SID | 条数 |
| --- | --- | --- | --- |
| HARA → SG | Hazardous Event → Safety Goal | `PT_HARA_SG` | 6 |
| SG → FSC | Safety Goal → Functional Safety Concept | `PT_SG_FSC` | 6 |
| FSC → FSR | Functional Safety Concept → Requirement | `PT_FSC_FSR` | 10 |
| FSR → ECU | Requirement → ECU | `PT_FSR_ECU` | 10 |
| SVC → IFC | Service → Interface | `PT_SVC_IFC` | 4 |
| IFC → EP | Interface → Endpoint | `PT_IFC_EP` | 5 |
| EP → VLAN | Endpoint → VLAN | `PT_EP_VLAN` | 5 |
| VLAN → CTRL | VLAN → Controller | `PT_VLAN_CTRL` | 3 |

### 属性与角色

- 属性：`AT_ASIL`（枚举 QM/A/B/C/D）、`AT_SEVERITY`（枚举 S0~S3）、`AT_SAFE_STATE`、`AT_VLAN_ID`（int）、`AT_IP_SUBNET`。
- 逻辑角色（`roles.json`）：`HARA_Event`、`SafetyGoal`、`FunctionalSafetyConcept`、`FunctionalSafetyRequirement`、`ECU`、`SOA_Service`、`SOA_Interface`、`SOA_Endpoint`、`VLAN`、`Controller`。

## RVF 二进制描述样例（重点）

以下 2 个 Item 的 `<Description>` **只有 `<Binary>`、没有 `<Plain>`**，用于验证导入器的 RVF 告警逻辑（必须落 `desc_format='rvf_binary'`、`desc_plain` 保持 `NULL`，禁止写空字符串冒充已解析）：

| external_xid | 名称 | 类型 |
| --- | --- | --- |
| `xid-sg-005` | Limit drive torque on torque sensor fault | SG |
| `xid-ep-004` | SteeringAngleEndpointB | EP |

- XML 中表现为 `<Description><Binary encoding="base64">…</Binary></Description>`，无 `<Plain>` 子节点。
- SQLite 快照中对应行 `desc_format='rvf_binary'`、`desc_plain IS NULL`、`desc_raw_ref='rvf/<external_xid>.rvf.b64'`。
- 其余 46 个 Item 为 `desc_format='plain'` 且 `desc_plain` 非空。

## ModelExchange XML 结构

```xml
<ModelExchange version="1.0" generator="webtest-synthetic-fixture">
  <Info>
    <Name>…</Name>
    <ExportDate>2026-01-01T00:00:00Z</ExportDate>
    <ExportConfig>
      <IncludePlainDescriptionsValue>True</IncludePlainDescriptionsValue>
      <IncludeBinaryDescriptionsValue>True</IncludeBinaryDescriptionsValue>
      <IncludePartsValue>True</IncludePartsValue>
      <IncludeMetaModelValue>True</IncludeMetaModelValue>
    </ExportConfig>
  </Info>
  <Meta>
    <ObjTypes><ObjType sid name description/></ObjTypes>
    <ItemTypes><ItemType sid name description/></ItemTypes>
    <PartTypes><PartType sid name ownerTypeSid defObjTypeSid multiplicity isReference description/></PartTypes>
    <AttributeTypes><AttributeType sid name dataType isMultivalue defaultValue description><EnumValues>…</EnumValues></AttributeType></AttributeTypes>
  </Meta>
  <Items>
    <Item xid typeSid name version versionNum status isLatest library>
      <Description><Plain>…</Plain> | <Binary encoding="base64">…</Binary></Description>
      <Attributes><Attribute sid value/></Attributes>
      <Parts><Part xid partTypeSid defXid sortOrder><Attributes>…</Attributes></Part></Parts>
    </Item>
  </Items>
</ModelExchange>
```

要点：

- `ObjType` 与 `ItemType` 共用同一 SID 集合（`HARA`、`SG`、…），因此 `PartType.defObjTypeSid` 直接指向目标 Item 类型的 SID，便于追溯与校验。
- 所有边挂在 `owner` 侧 `<Item>` 的 `<Parts>` 下；`defXid` 引用另一 Item 的 `xid`。
- `Item` 的 `library` 属性是 `roles/libraries` 的键（`lib-safety` / `lib-soa`），不是名称。

## SQLite 快照说明

`synthetic_demo.sqlite` 是标准快照结构，仅包含 10 张业务表，列名与后端 ORM 完全一致（测试逐一比对列集合）：

`workspaces`、`meta_obj_types`、`meta_item_types`、`meta_part_types`、`meta_attribute_types`、`meta_type_attributes`、`role_mappings`、`libraries`、`items`、`parts`。

- 主键为 SQLite 原生 32 位 hex UUID（与 SQLAlchemy `Uuid` 在 SQLite 下的存储一致），由 `uuid5(NAMESPACE_URL, "webtest.synthetic_demo/" + key)` 生成。
- JSON 列（`attributes`、`enum_values`、`default_value`、`metadata_json`）存 JSON 文本。
- 外键开启后可正常校验（`PRAGMA foreign_key_check` 为空）；所有 Item 均已发布冻结（`status='Released'`、`is_frozen=1`）。
- 未包含治理/权限表（`issues`、`view_configs`、`users` 等），由主库或后续任务自行补齐。

## 测试引用方式

`apps/api/tests/test_synthetic_fixtures.py` 演示了推荐用法：

```python
import subprocess, sys, tempfile
from pathlib import Path

SCRIPT = Path("fixtures/synthetic_demo/generate_synthetic_demo.py")
out = Path(tempfile.mkdtemp())
subprocess.run([sys.executable, str(SCRIPT), "--out-dir", str(out)], check=True)
# out / "synthetic_demo.sqlite"、out / "model_exchange_demo.xml" 等即可使用
```
