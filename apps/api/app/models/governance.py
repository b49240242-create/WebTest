"""治理层表：issues / issue_refs、view_configs、consistency_*、audit_logs、import_jobs（TASK-004）。"""
from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    false,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import (
    Base,
    CreatedAtMixin,
    JSONType,
    TimestampMixin,
    UUIDPrimaryKeyMixin,
)
from app.models.enums import (
    ImportJobStatus,
    IssueStatus,
    RunStatus,
    Severity,
    SourceType,
    ViewType,
    enum_type,
)


class Issue(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """问题 / 变更工单（New → Assigned → Resolved → Closed）。"""

    __tablename__ = "issues"
    __table_args__ = (Index("ix_issues_workspace_status", "workspace_id", "status"),)

    workspace_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("workspaces.id", ondelete="CASCADE", name="fk_issues_workspace"),
        nullable=False,
    )
    title: Mapped[str] = mapped_column(String(300), nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    status: Mapped[IssueStatus] = mapped_column(
        enum_type(IssueStatus, "issue_status"),
        nullable=False,
        server_default=IssueStatus.NEW.value,
        default=IssueStatus.NEW,
    )
    assignee_user_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL", name="fk_issues_assignee"),
        nullable=True,
    )
    created_by: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL", name="fk_issues_created_by"),
        nullable=True,
    )


class IssueRef(UUIDPrimaryKeyMixin, CreatedAtMixin, Base):
    """问题与 items / parts 的关联（至少指向其一）。"""

    __tablename__ = "issue_refs"
    __table_args__ = (
        CheckConstraint("item_id IS NOT NULL OR part_id IS NOT NULL", name="target_present"),
        Index("ix_issue_refs_issue", "issue_id"),
        Index("ix_issue_refs_item", "item_id"),
        Index("ix_issue_refs_part", "part_id"),
    )

    issue_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("issues.id", ondelete="CASCADE", name="fk_issue_refs_issue"),
        nullable=False,
    )
    item_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("items.id", ondelete="CASCADE", name="fk_issue_refs_item"),
        nullable=True,
    )
    part_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("parts.id", ondelete="CASCADE", name="fk_issue_refs_part"),
        nullable=True,
    )


class ViewConfig(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """声明式视图配置：Grid / Graph / Chart / Consistency Check。"""

    __tablename__ = "view_configs"
    __table_args__ = (Index("ix_view_configs_workspace_type", "workspace_id", "view_type"),)

    workspace_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("workspaces.id", ondelete="CASCADE", name="fk_view_configs_workspace"),
        nullable=False,
    )
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    view_type: Mapped[ViewType] = mapped_column(
        enum_type(ViewType, "view_config_type"), nullable=False
    )
    config: Mapped[dict[str, Any]] = mapped_column(JSONType, nullable=False, default=dict)
    is_shared: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default=false(), default=False
    )
    created_by: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL", name="fk_view_configs_created_by"),
        nullable=True,
    )


class ConsistencyRun(UUIDPrimaryKeyMixin, CreatedAtMixin, Base):
    """一致性检查执行记录。"""

    __tablename__ = "consistency_runs"
    __table_args__ = (
        Index("ix_consistency_runs_workspace_created", "workspace_id", "created_at"),
    )

    workspace_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("workspaces.id", ondelete="CASCADE", name="fk_consistency_runs_workspace"),
        nullable=False,
    )
    rule_pack_version: Mapped[str | None] = mapped_column(String(50), nullable=True)
    status: Mapped[RunStatus] = mapped_column(
        enum_type(RunStatus, "consistency_run_status"),
        nullable=False,
        server_default=RunStatus.PENDING.value,
        default=RunStatus.PENDING,
    )
    summary_json: Mapped[dict[str, Any] | None] = mapped_column(JSONType, nullable=True)
    triggered_by: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL", name="fk_consistency_runs_triggered_by"),
        nullable=True,
    )
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class ConsistencyFinding(UUIDPrimaryKeyMixin, CreatedAtMixin, Base):
    """一致性检查命中项。"""

    __tablename__ = "consistency_findings"
    __table_args__ = (
        Index("ix_consistency_findings_run_severity", "run_id", "severity"),
        Index("ix_consistency_findings_run_rule", "run_id", "rule_id"),
    )

    run_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("consistency_runs.id", ondelete="CASCADE", name="fk_consistency_findings_run"),
        nullable=False,
    )
    rule_id: Mapped[str] = mapped_column(String(100), nullable=False)
    severity: Mapped[Severity] = mapped_column(
        enum_type(Severity, "finding_severity"), nullable=False
    )
    # 多态目标：item / part（不设 DB 级外键，避免多态引用歧义）
    target_type: Mapped[str] = mapped_column(String(20), nullable=False)
    target_id: Mapped[uuid.UUID | None] = mapped_column(nullable=True)
    target_external_xid: Mapped[str | None] = mapped_column(String(128), nullable=True)
    message: Mapped[str] = mapped_column(Text, nullable=False)
    suggestion: Mapped[str | None] = mapped_column(Text, nullable=True)
    details: Mapped[dict[str, Any] | None] = mapped_column(JSONType, nullable=True)


class AuditLog(UUIDPrimaryKeyMixin, CreatedAtMixin, Base):
    """全量写操作审计（含变更前后 JSON Diff）。"""

    __tablename__ = "audit_logs"
    __table_args__ = (
        Index("ix_audit_logs_workspace_created", "workspace_id", "created_at"),
        Index("ix_audit_logs_object", "object_type", "object_external_xid"),
    )

    workspace_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("workspaces.id", ondelete="CASCADE", name="fk_audit_logs_workspace"),
        nullable=False,
    )
    actor_user_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL", name="fk_audit_logs_actor"),
        nullable=True,
    )
    action: Mapped[str] = mapped_column(String(50), nullable=False)
    object_type: Mapped[str] = mapped_column(String(50), nullable=False)
    object_id: Mapped[uuid.UUID | None] = mapped_column(nullable=True)
    object_external_xid: Mapped[str | None] = mapped_column(String(128), nullable=True)
    before_json: Mapped[dict[str, Any] | None] = mapped_column(JSONType, nullable=True)
    after_json: Mapped[dict[str, Any] | None] = mapped_column(JSONType, nullable=True)
    reason: Mapped[str | None] = mapped_column(Text, nullable=True)


class ImportJob(UUIDPrimaryKeyMixin, CreatedAtMixin, Base):
    """异步导入任务（SSE 进度推送的数据源）。"""

    __tablename__ = "import_jobs"
    __table_args__ = (
        CheckConstraint("progress >= 0 AND progress <= 100", name="progress_range"),
        Index("ix_import_jobs_status_created", "status", "created_at"),
        Index("ix_import_jobs_workspace", "workspace_id"),
    )

    # 可空：导入开始时尚无 workspace，由任务内部创建后再回填
    workspace_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("workspaces.id", ondelete="CASCADE", name="fk_import_jobs_workspace"),
        nullable=True,
    )
    source_type: Mapped[SourceType] = mapped_column(
        enum_type(SourceType, "import_source_type"), nullable=False
    )
    filename: Mapped[str | None] = mapped_column(String(300), nullable=True)
    status: Mapped[ImportJobStatus] = mapped_column(
        enum_type(ImportJobStatus, "import_job_status"),
        nullable=False,
        server_default=ImportJobStatus.PENDING.value,
        default=ImportJobStatus.PENDING,
    )
    progress: Mapped[int] = mapped_column(
        Integer, nullable=False, server_default="0", default=0
    )
    stats_json: Mapped[dict[str, Any] | None] = mapped_column(JSONType, nullable=True)
    warnings_json: Mapped[list[Any] | None] = mapped_column(JSONType, nullable=True)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
