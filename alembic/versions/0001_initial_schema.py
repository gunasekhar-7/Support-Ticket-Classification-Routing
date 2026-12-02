"""initial schema

Revision ID: 0001_initial_schema
Revises:
Create Date: 2026-10-31 10:00:00.000000

"""
from __future__ import annotations

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = "0001_initial_schema"
down_revision: Union[str, None] = None
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "users",
        sa.Column("id", sa.String(length=100), nullable=False),
        sa.Column("username", sa.String(length=100), nullable=False),
        sa.Column("email", sa.String(length=255), nullable=True),
        sa.Column("hashed_password", sa.String(length=255), nullable=False),
        sa.Column("role", sa.Enum("admin", "user", "service", name="userrole"), nullable=False),
        sa.Column("is_active", sa.Boolean(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(op.f("ix_users_username"), "users", ["username"], unique=True)
    op.create_index(op.f("ix_users_email"), "users", ["email"], unique=True)

    op.create_table(
        "ticket_categories",
        sa.Column("id", sa.String(length=100), nullable=False),
        sa.Column("name", sa.String(length=50), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(op.f("ix_ticket_categories_name"), "ticket_categories", ["name"], unique=True)

    op.create_table(
        "routing_rules",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("name", sa.String(length=100), nullable=False),
        sa.Column("category", sa.Enum("technical", "billing", "account", "general", "security", "feature_request", "bug_report", name="ticketcategory"), nullable=True),
        sa.Column("priority", sa.Enum("low", "medium", "high", "critical", name="ticketpriority"), nullable=True),
        sa.Column("team", sa.String(length=100), nullable=False),
        sa.Column("sla_hours", sa.Integer(), nullable=False),
        sa.Column("escalation_level", sa.Integer(), nullable=False),
        sa.Column("conditions", sa.Text(), nullable=True),
        sa.Column("is_active", sa.Boolean(), nullable=False),
        sa.Column("priority_order", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(op.f("ix_routing_rules_name"), "routing_rules", ["name"], unique=True)

    op.create_table(
        "classifications",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("subject", sa.String(length=500), nullable=False),
        sa.Column("body", sa.Text(), nullable=False),
        sa.Column("customer_id", sa.String(length=100), nullable=True),
        sa.Column("customer_email", sa.String(length=255), nullable=True),
        sa.Column("category", sa.Enum("technical", "billing", "account", "general", "security", "feature_request", "bug_report", name="ticketcategory"), nullable=False),
        sa.Column("confidence", sa.Float(), nullable=False),
        sa.Column("subcategory", sa.String(length=100), nullable=True),
        sa.Column("priority", sa.Enum("low", "medium", "high", "critical", name="ticketpriority"), nullable=False),
        sa.Column("suggested_team", sa.String(length=100), nullable=False),
        sa.Column("tags", sa.Text(), nullable=True),
        sa.Column("model_version", sa.String(length=100), nullable=False),
        sa.Column("processing_time_ms", sa.Float(), nullable=False),
        sa.Column("request_id", sa.String(length=36), nullable=True),
        sa.Column("user_id", sa.String(length=100), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(op.f("ix_classifications_category"), "classifications", ["category"], unique=False)
    op.create_index(op.f("ix_classifications_priority"), "classifications", ["priority"], unique=False)
    op.create_index(op.f("ix_classifications_customer_id"), "classifications", ["customer_id"], unique=False)
    op.create_index(op.f("ix_classifications_created_at"), "classifications", ["created_at"], unique=False)
    op.create_index(op.f("ix_classifications_request_id"), "classifications", ["request_id"], unique=False)
    op.create_index(op.f("ix_classifications_user_created"), "classifications", ["user_id", "created_at"], unique=False)
    op.create_index(
        op.f("ix_classifications_category_priority_created"),
        "classifications",
        ["category", "priority", "created_at"],
        unique=False,
    )

    op.create_table(
        "audit_logs",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("action", sa.Enum("classification_created", "classification_updated", "login_success", "login_failed", "token_refreshed", "routing_rule_created", "routing_rule_updated", "routing_rule_deleted", "user_created", "user_updated", name="auditaction"), nullable=False),
        sa.Column("entity_type", sa.String(length=50), nullable=False),
        sa.Column("entity_id", sa.String(length=100), nullable=False),
        sa.Column("classification_id", sa.String(length=36), nullable=True),
        sa.Column("user_id", sa.String(length=100), nullable=True),
        sa.Column("request_id", sa.String(length=36), nullable=True),
        sa.Column("ip_address", sa.String(length=45), nullable=True),
        sa.Column("user_agent", sa.Text(), nullable=True),
        sa.Column("old_values", sa.Text(), nullable=True),
        sa.Column("new_values", sa.Text(), nullable=True),
        sa.Column("extra_data", sa.Text(), nullable=True),
        sa.Column("success", sa.Boolean(), nullable=False),
        sa.Column("error_message", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["classification_id"], ["classifications.id"], ),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(op.f("ix_audit_logs_action"), "audit_logs", ["action"], unique=False)
    op.create_index(op.f("ix_audit_logs_entity_type"), "audit_logs", ["entity_type"], unique=False)
    op.create_index(op.f("ix_audit_logs_entity_id"), "audit_logs", ["entity_id"], unique=False)
    op.create_index(op.f("ix_audit_logs_user_id"), "audit_logs", ["user_id"], unique=False)
    op.create_index(op.f("ix_audit_logs_request_id"), "audit_logs", ["request_id"], unique=False)
    op.create_index(op.f("ix_audit_logs_created_at"), "audit_logs", ["created_at"], unique=False)
    op.create_index(op.f("ix_audit_logs_classification_id"), "audit_logs", ["classification_id"], unique=False)
    op.create_index(op.f("ix_audit_logs_user_created"), "audit_logs", ["user_id", "created_at"], unique=False)
    op.create_index(op.f("ix_audit_logs_entity_created"), "audit_logs", ["entity_type", "entity_id", "created_at"], unique=False)
    op.create_index(op.f("ix_audit_logs_action_created"), "audit_logs", ["action", "created_at"], unique=False)


def downgrade() -> None:
    op.drop_index(op.f("ix_audit_logs_action_created"), table_name="audit_logs")
    op.drop_index(op.f("ix_audit_logs_entity_created"), table_name="audit_logs")
    op.drop_index(op.f("ix_audit_logs_user_created"), table_name="audit_logs")
    op.drop_index(op.f("ix_audit_logs_classification_id"), table_name="audit_logs")
    op.drop_index(op.f("ix_audit_logs_action"), table_name="audit_logs")
    op.drop_index(op.f("ix_audit_logs_entity_type"), table_name="audit_logs")
    op.drop_index(op.f("ix_audit_logs_entity_id"), table_name="audit_logs")
    op.drop_index(op.f("ix_audit_logs_user_id"), table_name="audit_logs")
    op.drop_index(op.f("ix_audit_logs_request_id"), table_name="audit_logs")
    op.drop_index(op.f("ix_audit_logs_created_at"), table_name="audit_logs")
    op.drop_table("audit_logs")
    op.drop_index(op.f("ix_classifications_category_priority_created"), table_name="classifications")
    op.drop_index(op.f("ix_classifications_user_created"), table_name="classifications")
    op.drop_index(op.f("ix_classifications_request_id"), table_name="classifications")
    op.drop_index(op.f("ix_classifications_created_at"), table_name="classifications")
    op.drop_index(op.f("ix_classifications_customer_id"), table_name="classifications")
    op.drop_index(op.f("ix_classifications_priority"), table_name="classifications")
    op.drop_index(op.f("ix_classifications_category"), table_name="classifications")
    op.drop_table("classifications")
    op.drop_index(op.f("ix_routing_rules_name"), table_name="routing_rules")
    op.drop_table("routing_rules")
    op.drop_index(op.f("ix_ticket_categories_name"), table_name="ticket_categories")
    op.drop_table("ticket_categories")
    op.drop_index(op.f("ix_users_email"), table_name="users")
    op.drop_index(op.f("ix_users_username"), table_name="users")
    op.drop_table("users")