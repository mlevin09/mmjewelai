"""Additive ST-02 immutable decisions and write-once delivery; no historical rewrite."""

import sqlalchemy as sa
from alembic import op

revision = "0026_clarification_round"
down_revision = "0025_llm_control"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "clarification_round_turn",
        sa.Column(
            "session_id",
            sa.Uuid(),
            sa.ForeignKey("design_session.session_id", ondelete="RESTRICT"),
            primary_key=True,
        ),
        sa.Column("request_id", sa.Uuid(), primary_key=True),
        sa.Column(
            "organization_id",
            sa.Uuid(),
            sa.ForeignKey("organization.organization_id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("sequence", sa.Integer(), nullable=False),
        sa.Column(
            "message_id",
            sa.Uuid(),
            sa.ForeignKey("message.message_id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("design_id", sa.Uuid(), nullable=False),
        sa.Column("parent_revision_id", sa.Uuid(), nullable=False),
        sa.Column("result_revision_id", sa.Uuid(), nullable=False),
        sa.Column("payload", sa.JSON(), nullable=False),
        sa.Column("payload_hash", sa.String(64), nullable=False),
        sa.Column("delivery_payload", sa.JSON(none_as_null=True), nullable=True),
        sa.Column("delivery_hash", sa.String(64), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("session_id", "sequence", name="uq_clarification_round_sequence"),
        sa.CheckConstraint("sequence > 0", name="ck_clarification_round_sequence"),
        sa.CheckConstraint(
            "(delivery_payload IS NULL) = (delivery_hash IS NULL)",
            name="ck_clarification_round_delivery_pair",
        ),
        *[
            sa.ForeignKeyConstraint(
                ["session_id", column, "design_id"],
                [
                    "specification_revision.session_id",
                    "specification_revision.revision_id",
                    "specification_revision.design_id",
                ],
                ondelete="RESTRICT",
            )
            for column in ("parent_revision_id", "result_revision_id")
        ],
    )
    op.execute("""
CREATE FUNCTION protect_clarification_round() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  IF TG_OP = 'DELETE' THEN RAISE EXCEPTION 'Clarification history is immutable'; END IF;
  IF (to_jsonb(OLD) - 'delivery_payload' - 'delivery_hash') IS DISTINCT FROM
     (to_jsonb(NEW) - 'delivery_payload' - 'delivery_hash') OR
     OLD.delivery_payload IS NOT NULL OR NEW.delivery_payload IS NULL OR NEW.delivery_hash IS NULL
  THEN RAISE EXCEPTION 'Clarification source/delivery is immutable'; END IF;
  RETURN NEW;
END;
$$;
CREATE TRIGGER clarification_round_immutable BEFORE UPDATE OR DELETE ON clarification_round_turn
FOR EACH ROW EXECUTE FUNCTION protect_clarification_round();
""")


def downgrade():
    if op.get_bind().scalar(sa.text("SELECT 1 FROM clarification_round_turn LIMIT 1")):
        raise RuntimeError("Retained ST-02 history requires reviewed retention before downgrade")
    op.drop_table("clarification_round_turn")
    op.execute("DROP FUNCTION protect_clarification_round()")
