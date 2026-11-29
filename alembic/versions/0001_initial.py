"""initial contract field review schema

Revision ID: 0001_initial
Revises:
Create Date: 2026-11-29
"""
from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0001_initial"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "doc_contract",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("org_id", sa.String(36), nullable=False),
        sa.Column("site_id", sa.String(36), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_by", sa.String(64), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_by", sa.String(64), nullable=False),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("title", sa.String(200), nullable=False),
        sa.Column("status", sa.String(20), nullable=False, server_default="review_pending"),
        sa.Column("confirmed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("confirmed_by", sa.String(64), nullable=True),
        sa.CheckConstraint(
            "status IN ('review_pending', 'confirmed')", name="ck_doc_contract_status_enum"
        ),
    )
    op.create_index("ix_doc_contract_org_id", "doc_contract", ["org_id"])

    op.create_table(
        "doc_contract_field",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("org_id", sa.String(36), nullable=False),
        sa.Column("site_id", sa.String(36), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_by", sa.String(64), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_by", sa.String(64), nullable=False),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("contract_id", sa.String(36), sa.ForeignKey("doc_contract.id", ondelete="CASCADE"), nullable=False),
        sa.Column("field_key", sa.String(64), nullable=False),
        sa.Column("display_name", sa.String(120), nullable=False),
        sa.Column("value_type", sa.String(16), nullable=False),
        sa.Column("value_normalized", sa.Text(), nullable=True),
        sa.Column("value_raw", sa.Text(), nullable=True),
        sa.Column("confidence", sa.Float(), nullable=False, server_default="0"),
        sa.Column("review_state", sa.String(20), nullable=False, server_default="review_pending"),
        sa.Column("flags", sa.JSON(), nullable=False),
        sa.Column("location", sa.JSON(), nullable=True),
        sa.Column("candidates", sa.JSON(), nullable=False),
        sa.Column("sort_order", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("version", sa.Integer(), nullable=False, server_default="1"),
        sa.UniqueConstraint("contract_id", "field_key", name="uq_doc_contract_field_contract_field_key"),
        sa.CheckConstraint(
            "review_state IN ('review_pending', 'edited', 'confirmed')",
            name="ck_doc_contract_field_review_state_enum",
        ),
        sa.CheckConstraint("confidence >= 0 AND confidence <= 1", name="ck_doc_contract_field_confidence_range"),
        sa.CheckConstraint("version >= 1", name="ck_doc_contract_field_version_positive"),
    )
    op.create_index("ix_doc_contract_field_contract_id", "doc_contract_field", ["contract_id"])
    op.create_index("ix_doc_contract_field_field_key", "doc_contract_field", ["field_key"])

    op.create_table(
        "doc_contract_field_history",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("org_id", sa.String(36), nullable=False),
        sa.Column("site_id", sa.String(36), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_by", sa.String(64), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_by", sa.String(64), nullable=False),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("field_id", sa.String(36), sa.ForeignKey("doc_contract_field.id", ondelete="CASCADE"), nullable=False),
        sa.Column("version_from", sa.Integer(), nullable=False),
        sa.Column("version_to", sa.Integer(), nullable=False),
        sa.Column("action", sa.String(16), nullable=False),
        sa.Column("value_before", sa.Text(), nullable=True),
        sa.Column("value_after", sa.Text(), nullable=True),
        sa.Column("review_state_before", sa.String(20), nullable=False),
        sa.Column("review_state_after", sa.String(20), nullable=False),
        sa.Column("reason", sa.Text(), nullable=True),
        sa.Column("actor", sa.String(64), nullable=False),
    )
    op.create_index("ix_doc_contract_field_history_field_id", "doc_contract_field_history", ["field_id"])

    op.create_table(
        "doc_contract_validation_issue",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("org_id", sa.String(36), nullable=False),
        sa.Column("site_id", sa.String(36), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_by", sa.String(64), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_by", sa.String(64), nullable=False),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("contract_id", sa.String(36), sa.ForeignKey("doc_contract.id", ondelete="CASCADE"), nullable=False),
        sa.Column("field_id", sa.String(36), nullable=True),
        sa.Column("code", sa.String(64), nullable=False),
        sa.Column("severity", sa.String(8), nullable=False),
        sa.Column("status", sa.String(12), nullable=False, server_default="open"),
        sa.Column("message", sa.Text(), nullable=False),
        sa.Column("detail", sa.JSON(), nullable=True),
        sa.Column("evaluated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("severity IN ('block', 'warn')", name="ck_doc_contract_validation_issue_severity_enum"),
        sa.CheckConstraint("status IN ('open', 'resolved')", name="ck_doc_contract_validation_issue_status_enum"),
    )
    op.create_index("ix_doc_contract_validation_issue_contract_id", "doc_contract_validation_issue", ["contract_id"])
    op.create_index("ix_doc_contract_validation_issue_field_id", "doc_contract_validation_issue", ["field_id"])

    op.create_table(
        "doc_contract_recount_job",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("org_id", sa.String(36), nullable=False),
        sa.Column("site_id", sa.String(36), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_by", sa.String(64), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_by", sa.String(64), nullable=False),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("contract_id", sa.String(36), sa.ForeignKey("doc_contract.id", ondelete="CASCADE"), nullable=False),
        sa.Column("field_key", sa.String(64), nullable=False),
        sa.Column("trigger", sa.String(16), nullable=False),
        sa.Column("status", sa.String(12), nullable=False, server_default="queued"),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint("status IN ('queued', 'done')", name="ck_doc_contract_recount_job_status_enum"),
    )
    op.create_index("ix_doc_contract_recount_job_contract_id", "doc_contract_recount_job", ["contract_id"])


def downgrade() -> None:
    op.drop_table("doc_contract_recount_job")
    op.drop_table("doc_contract_validation_issue")
    op.drop_table("doc_contract_field_history")
    op.drop_table("doc_contract_field")
    op.drop_table("doc_contract")
