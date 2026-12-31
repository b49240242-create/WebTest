"""领域枚举与可移植枚举列类型（TASK-004）。

所有枚举以 `native_enum=False` 的 VARCHAR + CHECK 约束落库：
- SQLite / PostgreSQL 行为一致；
- Alembic 迁移不涉及 PostgreSQL 原生 ENUM 的创建/删除，`downgrade base` 干净可靠。
"""
from __future__ import annotations

from enum import Enum

from sqlalchemy import Enum as SAEnum


def enum_type(enum_cls: type[Enum], name: str, length: int = 32) -> SAEnum:
    """构造可移植枚举列类型：存枚举 value，生成 CHECK 约束，不建原生 ENUM。"""
    return SAEnum(
        enum_cls,
        name=name,
        native_enum=False,
        length=length,
        values_callable=lambda e: [m.value for m in e],
        validate_strings=True,
        create_constraint=True,
    )


class SourceType(str, Enum):
    SQLITE = "sqlite"
    XML = "xml"
    NATIVE = "native"


class BindingKind(str, Enum):
    ITEM = "item"
    PART = "part"


class AttributeDataType(str, Enum):
    STRING = "string"
    INT = "int"
    FLOAT = "float"
    BOOL = "bool"
    ENUM = "enum"
    DATE = "date"
    TEXT = "text"
    XML = "xml"


class VersionStatus(str, Enum):
    IN_WORK = "InWork"
    IN_REVIEW = "InReview"
    RELEASED = "Released"
    DEPRECATED = "Deprecated"


class DescFormat(str, Enum):
    NONE = "none"
    PLAIN = "plain"
    HTML = "html"
    RVF_BINARY = "rvf_binary"


class IssueStatus(str, Enum):
    NEW = "New"
    ASSIGNED = "Assigned"
    RESOLVED = "Resolved"
    CLOSED = "Closed"


class Severity(str, Enum):
    ERROR = "error"
    WARNING = "warning"
    INFO = "info"


class ViewType(str, Enum):
    GRID = "grid"
    GRAPH = "graph"
    CHART = "chart"
    CONSISTENCY = "consistency"


class RunStatus(str, Enum):
    PENDING = "pending"
    RUNNING = "running"
    SUCCEEDED = "succeeded"
    FAILED = "failed"


class PrincipalType(str, Enum):
    USER = "user"
    GROUP = "group"


class Permission(str, Enum):
    READ = "read"
    WRITE = "write"
    RELEASE = "release"
    ADMIN = "admin"


class ImportJobStatus(str, Enum):
    PENDING = "pending"
    RUNNING = "running"
    SUCCEEDED = "succeeded"
    FAILED = "failed"
