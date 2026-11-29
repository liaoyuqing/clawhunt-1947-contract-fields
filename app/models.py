from __future__ import annotations

import uuid
from datetime import date, datetime, timezone

from sqlalchemy import (
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    Integer,
    JSON,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .db import Base


def _uuid() -> str:
    return str(uuid.uuid4())


def _now() -> datetime:
    return datetime.now(timezone.utc)


class OrgSiteMixin:
    """统一业务表列：id(UUID)、org_id、site_id、审计列、软删除。"""

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    org_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    site_id: Mapped[str | None] = mapped_column(String(36), nullable=True, index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, nullable=False)
    created_by: Mapped[str] = mapped_column(String(64), nullable=False, default="system")
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, onupdate=_now, nullable=False)
    updated_by: Mapped[str] = mapped_column(String(64), nullable=False, default="system")
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class Contract(OrgSiteMixin, Base):
    __tablename__ = "doc_contract"
    __table_args__ = (
        CheckConstraint("status IN ('review_pending', 'confirmed')", name="status_enum"),
    )

    title: Mapped[str] = mapped_column(String(200), nullable=False)
    # review_pending：核对中，字段可改；confirmed：已定稿，字段只读。
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="review_pending")
    confirmed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    confirmed_by: Mapped[str | None] = mapped_column(String(64), nullable=True)

    fields: Mapped[list["ContractField"]] = relationship(
        back_populates="contract",
        cascade="all, delete-orphan",
        order_by="ContractField.sort_order",
    )


class ContractField(OrgSiteMixin, Base):
    __tablename__ = "doc_contract_field"
    __table_args__ = (
        UniqueConstraint("contract_id", "field_key", name="contract_field_key"),
        CheckConstraint(
            "review_state IN ('review_pending', 'edited', 'confirmed')",
            name="review_state_enum",
        ),
        CheckConstraint("confidence >= 0 AND confidence <= 1", name="confidence_range"),
        CheckConstraint("version >= 1", name="version_positive"),
    )

    contract_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("doc_contract.id", ondelete="CASCADE"), nullable=False, index=True
    )
    field_key: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    display_name: Mapped[str] = mapped_column(String(120), nullable=False)
    # text / date / money_fen / rate_bp / uscc —— 决定 PATCH 的校验分支。
    value_type: Mapped[str] = mapped_column(String(16), nullable=False)
    value_normalized: Mapped[str | None] = mapped_column(Text, nullable=True)
    value_raw: Mapped[str | None] = mapped_column(Text, nullable=True)
    confidence: Mapped[float] = mapped_column(nullable=False, default=0.0)
    review_state: Mapped[str] = mapped_column(String(20), nullable=False, default="review_pending")
    flags: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    # location = {page, bboxes: [[x0,y0,x1,y1], ...], char_start, char_end}
    location: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    # candidates = [{value_normalized, value_raw, confidence, source}]，最多 3 个
    candidates: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    sort_order: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    # 乐观锁版本号：PATCH/accept/pick 都会自增，If-Match 比对的就是它。
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)

    contract: Mapped[Contract] = relationship(back_populates="fields")
    history: Mapped[list["FieldHistory"]] = relationship(
        back_populates="field",
        cascade="all, delete-orphan",
        order_by="FieldHistory.created_at",
    )


class FieldHistory(OrgSiteMixin, Base):
    """字段修改轨迹：每次 PATCH / accept / pick 追加一行，只追加不覆写。"""

    __tablename__ = "doc_contract_field_history"

    field_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("doc_contract_field.id", ondelete="CASCADE"), nullable=False, index=True
    )
    version_from: Mapped[int] = mapped_column(Integer, nullable=False)
    version_to: Mapped[int] = mapped_column(Integer, nullable=False)
    action: Mapped[str] = mapped_column(String(16), nullable=False)
    value_before: Mapped[str | None] = mapped_column(Text, nullable=True)
    value_after: Mapped[str | None] = mapped_column(Text, nullable=True)
    review_state_before: Mapped[str] = mapped_column(String(20), nullable=False)
    review_state_after: Mapped[str] = mapped_column(String(20), nullable=False)
    reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    actor: Mapped[str] = mapped_column(String(64), nullable=False)

    field: Mapped[ContractField] = relationship(back_populates="history")


class ValidationIssue(OrgSiteMixin, Base):
    """DOC-019 校验引擎的输出行。本单不实现引擎，只消费其结果。"""

    __tablename__ = "doc_contract_validation_issue"
    __table_args__ = (
        CheckConstraint("severity IN ('block', 'warn')", name="severity_enum"),
        CheckConstraint("status IN ('open', 'resolved')", name="status_enum"),
    )

    contract_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("doc_contract.id", ondelete="CASCADE"), nullable=False, index=True
    )
    field_id: Mapped[str | None] = mapped_column(String(36), nullable=True, index=True)
    code: Mapped[str] = mapped_column(String(64), nullable=False)
    severity: Mapped[str] = mapped_column(String(8), nullable=False)
    status: Mapped[str] = mapped_column(String(12), nullable=False, default="open")
    message: Mapped[str] = mapped_column(Text, nullable=False)
    detail: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    evaluated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, nullable=False)


class RecountJob(OrgSiteMixin, Base):
    """DOC-019 重算任务队列记录；单测用内联执行器，生产由队列消费者接管。"""

    __tablename__ = "doc_contract_recount_job"
    __table_args__ = (
        CheckConstraint("status IN ('queued', 'done')", name="status_enum"),
    )

    contract_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("doc_contract.id", ondelete="CASCADE"), nullable=False, index=True
    )
    field_key: Mapped[str] = mapped_column(String(64), nullable=False)
    trigger: Mapped[str] = mapped_column(String(16), nullable=False)
    status: Mapped[str] = mapped_column(String(12), nullable=False, default="queued")
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, nullable=False)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


__all__ = [
    "Contract",
    "ContractField",
    "FieldHistory",
    "RecountJob",
    "ValidationIssue",
]
