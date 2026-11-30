"""Knowledge Library Contract 2.0 (ADR 0048): kb_* tables, immutability triggers, DB roles.

Revision ID: 0024_knowledge_kb_foundation
Revises: 0023_initial_conversation_turn

Additive only: no existing table, row, payload or hash is changed. Published revisions and
release membership become immutable in PostgreSQL itself. Shared/preprod execution is not
authorized by ADR 0048.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0024_knowledge_kb_foundation"
down_revision: str | None = "0023_initial_conversation_turn"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

REVISION_TABLES = (
    "kb_validation_profile_revision",
    "kb_policy_revision",
    "kb_evidence_revision",
    "kb_claim_revision",
    "kb_term_revision",
    "kb_term_relation_revision",
    "kb_rule_revision",
)
# Rows that are never updated or deleted once written.
APPEND_ONLY_TABLES = (
    "kb_entity",
    "kb_attribute",
    "kb_claim",
    "kb_release",
    "kb_release_claim",
    "kb_release_artifact",
    "kb_release_legacy",
    "kb_release_seal",
    "kb_release_retirement",
    "kb_active_release_log",
    "kb_legacy_map",
    "kb_change_log",
)
ALL_TABLES = (
    *REVISION_TABLES,
    *APPEND_ONLY_TABLES,
    "kb_claim_evidence",
    "kb_active_release",
    "kb_caller",
)

# ADR0048 §11: content is readable only once published. Related identities,
# draft discovery mappings and audit logs must not provide a side door to drafts.
# Ordinary subqueries use the caller's RLS policies. Entity ancestor closure uses
# the narrow helper below to avoid querying the same table through its own policy.
READER_POLICIES = {
    **{table: "rev_state = 'published'" for table in REVISION_TABLES},
    **{
        table: f"EXISTS (SELECT 1 FROM kb_release_seal s WHERE s.release_id = {table}.release_id)"
        for table in (
            "kb_release",
            "kb_release_claim",
            "kb_release_artifact",
            "kb_release_legacy",
            "kb_release_retirement",
            "kb_active_release",
            "kb_active_release_log",
            "kb_change_log",
        )
    },
    "kb_claim": "EXISTS (SELECT 1 FROM kb_claim_revision r WHERE r.claim_id = kb_claim.claim_id)",
    "kb_entity": "entity_id IN (SELECT entity_id FROM kb_published_entity_ids())",
    "kb_attribute": """EXISTS (SELECT 1 FROM kb_claim c
        WHERE c.attribute_id = kb_attribute.attribute_id)""",
    "kb_claim_evidence": """EXISTS (SELECT 1 FROM kb_claim_revision r
        WHERE r.revision_id = kb_claim_evidence.revision_id)
        AND EXISTS (SELECT 1 FROM kb_evidence_revision e
        WHERE e.ev_revision_id = kb_claim_evidence.ev_revision_id)""",
    "kb_legacy_map": """EXISTS (SELECT 1 FROM kb_release_legacy l
        WHERE l.legacy_k_id = kb_legacy_map.legacy_k_id
          AND l.target_kind = kb_legacy_map.target_kind AND l.target_id = kb_legacy_map.target_id
          AND l.mapping_type = kb_legacy_map.mapping_type
          AND l.explanation = kb_legacy_map.explanation
          AND l.source_version = kb_legacy_map.source_version)""",
    # Seals contain the immutable original publication audit; caller configuration
    # is needed by the read-only Knowledge API and has no draft lifecycle.
    "kb_release_seal": "true",
    "kb_caller": "true",
}

TRIGGER_SQL = """
CREATE FUNCTION kb_forbid_published_revision_change() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  IF TG_OP = 'INSERT' THEN
    IF NEW.rev_state <> 'draft' THEN
      RAISE EXCEPTION 'kb: new revisions must start as draft (%)', TG_TABLE_NAME;
    END IF;
    RETURN NEW;
  END IF;
  IF OLD.rev_state = 'published' THEN
    RAISE EXCEPTION 'kb: published revision is immutable (%)', TG_TABLE_NAME;
  END IF;
  IF TG_OP = 'DELETE' THEN RETURN OLD; END IF;
  RETURN NEW;
END;
$$;
CREATE FUNCTION kb_forbid_change() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  RAISE EXCEPTION 'kb: % is append-only', TG_TABLE_NAME;
END;
$$;
CREATE FUNCTION kb_forbid_published_evidence_link() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE target text;
BEGIN
  IF TG_OP = 'DELETE' THEN target := OLD.revision_id; ELSE target := NEW.revision_id; END IF;
  IF EXISTS (SELECT 1 FROM kb_claim_revision r
             WHERE r.revision_id = target AND r.rev_state = 'published') THEN
    RAISE EXCEPTION 'kb: evidence of a published revision is immutable';
  END IF;
  IF TG_OP = 'UPDATE' AND EXISTS (SELECT 1 FROM kb_claim_revision r
             WHERE r.revision_id = OLD.revision_id AND r.rev_state = 'published') THEN
    RAISE EXCEPTION 'kb: evidence of a published revision is immutable';
  END IF;
  IF TG_OP = 'DELETE' THEN RETURN OLD; END IF;
  RETURN NEW;
END;
$$;
CREATE FUNCTION kb_log_active_release() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  INSERT INTO kb_active_release_log (slot, release_id, changed_at, changed_by, reason)
  VALUES (NEW.slot, NEW.release_id, NEW.changed_at, NEW.changed_by, NEW.reason);
  RETURN NEW;
END;
$$;
CREATE FUNCTION kb_forbid_active_release_delete() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  RAISE EXCEPTION 'kb: the active-release pointer can be switched, not deleted';
END;
$$;
CREATE TRIGGER kb_active_release_logged AFTER INSERT OR UPDATE ON kb_active_release
FOR EACH ROW EXECUTE FUNCTION kb_log_active_release();
CREATE TRIGGER kb_active_release_no_delete BEFORE DELETE ON kb_active_release
FOR EACH ROW EXECUTE FUNCTION kb_forbid_active_release_delete();
CREATE TRIGGER kb_claim_evidence_guard BEFORE INSERT OR UPDATE OR DELETE ON kb_claim_evidence
FOR EACH ROW EXECUTE FUNCTION kb_forbid_published_evidence_link();
"""

ROLE_SQL = """
DO $$
BEGIN
  IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'kb_reader') THEN
    CREATE ROLE kb_reader NOLOGIN;
  END IF;
  IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'kb_admin') THEN
    CREATE ROLE kb_admin NOLOGIN;
  END IF;
  EXECUTE format('GRANT USAGE ON SCHEMA %I TO kb_reader, kb_admin', current_schema());
END;
$$;
"""

ENTITY_READER_SQL = """
-- Entity parent closure is part of the portable publication. A policy subquery
-- against kb_entity itself would recursively invoke that same policy. This
-- read-only helper returns only IDs reachable from published revisions.
DO $ddl$
BEGIN
  EXECUTE format($definition$
    CREATE FUNCTION kb_published_entity_ids() RETURNS TABLE(entity_id text)
    LANGUAGE sql STABLE SECURITY DEFINER
    SET search_path = pg_catalog, %I, pg_temp
    AS $body$
      WITH RECURSIVE published AS (
        SELECT c.entity_id FROM kb_claim c JOIN kb_claim_revision r USING (claim_id)
        WHERE r.rev_state = 'published'
        UNION
        SELECT t.entity_id FROM kb_term_revision t WHERE t.rev_state = 'published'
      ), ancestors(entity_id) AS (
        SELECT p.entity_id FROM published p
        UNION
        SELECT e.parent_id FROM kb_entity e JOIN ancestors a ON e.entity_id = a.entity_id
        WHERE e.parent_id IS NOT NULL
      )
      SELECT a.entity_id::text FROM ancestors a
    $body$
  $definition$, current_schema());
END;
$ddl$;
REVOKE ALL ON FUNCTION kb_published_entity_ids() FROM PUBLIC;
GRANT EXECUTE ON FUNCTION kb_published_entity_ids() TO kb_reader, kb_admin;
"""


def upgrade() -> None:
    # ### commands auto generated by Alembic - please adjust! ###
    op.create_table(
        "kb_attribute",
        sa.Column("attribute_id", sa.String(length=80), nullable=False),
        sa.Column("value_type", sa.String(length=16), nullable=False),
        sa.Column("unit", sa.String(length=32), nullable=True),
        sa.Column("scale", sa.String(length=64), nullable=True),
        sa.Column("validation_profile_id", sa.String(length=80), nullable=False),
        sa.CheckConstraint(
            "value_type IN ('number','range','enum','text')", name="ck_kb_attribute_type"
        ),
        sa.PrimaryKeyConstraint("attribute_id"),
    )
    op.create_table(
        "kb_caller",
        sa.Column("caller_id", sa.String(length=80), nullable=False),
        sa.Column("description", sa.Text(), nullable=False),
        sa.Column(
            "purposes",
            sa.JSON().with_variant(postgresql.JSONB(astext_type=sa.Text()), "postgresql"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("caller_id"),
    )
    op.create_table(
        "kb_change_log",
        sa.Column("change_id", sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column("object_kind", sa.String(length=32), nullable=False),
        sa.Column("object_id", sa.String(length=200), nullable=False),
        sa.Column("action", sa.String(length=32), nullable=False),
        sa.Column("reason", sa.Text(), nullable=False),
        sa.Column("actor", sa.String(length=128), nullable=False),
        sa.Column("release_id", sa.String(length=80), nullable=True),
        sa.Column(
            "recorded_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("change_id"),
    )
    op.create_table(
        "kb_entity",
        sa.Column("entity_id", sa.String(length=160), nullable=False),
        sa.Column("entity_type", sa.String(length=64), nullable=False),
        sa.Column("parent_id", sa.String(length=160), nullable=True),
        sa.Column("label_ru", sa.Text(), nullable=True),
        sa.Column("label_en", sa.Text(), nullable=True),
        sa.Column("dictionary_domain_id", sa.String(length=80), nullable=True),
        sa.ForeignKeyConstraint(["parent_id"], ["kb_entity.entity_id"], ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("entity_id"),
    )
    op.create_table(
        "kb_evidence_revision",
        sa.Column("ev_revision_id", sa.String(length=120), nullable=False),
        sa.Column("ev_id", sa.String(length=80), nullable=False),
        sa.Column("org", sa.Text(), nullable=False),
        sa.Column("title", sa.Text(), nullable=False),
        sa.Column("url", sa.Text(), nullable=True),
        sa.Column("edition", sa.Text(), nullable=True),
        sa.Column("retrieved_at", sa.String(length=32), nullable=True),
        sa.Column("fragment", sa.Text(), nullable=False),
        sa.Column("tier", sa.String(length=4), nullable=False),
        sa.Column("snapshot_uri", sa.Text(), nullable=True),
        sa.Column("content_hash", sa.String(length=64), nullable=True),
        sa.Column("limitations", sa.Text(), nullable=True),
        sa.Column("rev_state", sa.String(length=32), nullable=False),
        sa.Column("reason", sa.Text(), nullable=False),
        sa.Column("created_by", sa.String(length=128), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint("rev_state IN ('draft','published')", name="ck_kb_evidence_state"),
        sa.CheckConstraint("tier IN ('Q1','Q2','Q3','Q4')", name="ck_kb_evidence_tier"),
        sa.PrimaryKeyConstraint("ev_revision_id"),
    )
    op.create_index(
        op.f("ix_kb_evidence_revision_ev_id"), "kb_evidence_revision", ["ev_id"], unique=False
    )
    op.create_table(
        "kb_legacy_map",
        sa.Column("legacy_k_id", sa.String(length=16), nullable=False),
        sa.Column("target_kind", sa.String(length=16), nullable=False),
        sa.Column("target_id", sa.String(length=200), nullable=False),
        sa.Column("mapping_type", sa.String(length=16), nullable=False),
        sa.Column("explanation", sa.Text(), nullable=False),
        sa.Column("source_version", sa.String(length=16), nullable=False),
        sa.CheckConstraint(
            "mapping_type IN ('one_to_one','split','merged','to_term','excluded')",
            name="ck_kb_legacy_mapping",
        ),
        sa.CheckConstraint(
            "target_kind IN ('claim','term','rule','excluded')", name="ck_kb_legacy_target"
        ),
        sa.PrimaryKeyConstraint("legacy_k_id", "target_kind", "target_id"),
    )
    op.create_table(
        "kb_policy_revision",
        sa.Column("policy_revision_id", sa.String(length=120), nullable=False),
        sa.Column("permission_code", sa.String(length=64), nullable=False),
        sa.Column("allowed_status", sa.String(length=32), nullable=False),
        sa.Column(
            "uses",
            sa.JSON().with_variant(postgresql.JSONB(astext_type=sa.Text()), "postgresql"),
            nullable=False,
        ),
        sa.Column("prompt_conditions", sa.Text(), nullable=False),
        sa.Column("forbidden", sa.Text(), nullable=False),
        sa.Column("conditions", sa.Text(), nullable=False),
        sa.Column("rev_state", sa.String(length=32), nullable=False),
        sa.Column("reason", sa.Text(), nullable=False),
        sa.Column("created_by", sa.String(length=128), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint("rev_state IN ('draft','published')", name="ck_kb_policy_state"),
        sa.PrimaryKeyConstraint("policy_revision_id"),
    )
    op.create_index(
        op.f("ix_kb_policy_revision_permission_code"),
        "kb_policy_revision",
        ["permission_code"],
        unique=False,
    )
    op.create_table(
        "kb_release",
        sa.Column("release_id", sa.String(length=80), nullable=False),
        sa.Column("base_release_id", sa.String(length=80), nullable=True),
        sa.Column("kind", sa.String(length=16), nullable=False),
        sa.Column(
            "published_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("published_by", sa.String(length=128), nullable=False),
        sa.Column("changelog", sa.Text(), nullable=False),
        sa.Column(
            "manifest",
            sa.JSON().with_variant(postgresql.JSONB(astext_type=sa.Text()), "postgresql"),
            nullable=False,
        ),
        sa.Column("checksum", sa.String(length=64), nullable=False),
        sa.Column(
            "validation_report",
            sa.JSON().with_variant(postgresql.JSONB(astext_type=sa.Text()), "postgresql"),
            nullable=False,
        ),
        sa.Column(
            "diff_report",
            sa.JSON().with_variant(postgresql.JSONB(astext_type=sa.Text()), "postgresql"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["base_release_id"], ["kb_release.release_id"], ondelete="RESTRICT"
        ),
        sa.PrimaryKeyConstraint("release_id"),
    )
    op.create_table(
        "kb_rule_revision",
        sa.Column("rule_revision_id", sa.String(length=160), nullable=False),
        sa.Column("rule_id", sa.String(length=120), nullable=False),
        sa.Column("kind", sa.String(length=40), nullable=False),
        sa.Column(
            "expression",
            sa.JSON().with_variant(postgresql.JSONB(astext_type=sa.Text()), "postgresql"),
            nullable=False,
        ),
        sa.Column(
            "depends_on",
            sa.JSON().with_variant(postgresql.JSONB(astext_type=sa.Text()), "postgresql"),
            nullable=False,
        ),
        sa.Column("status", sa.String(length=32), nullable=False),
        sa.Column("permission_code", sa.String(length=64), nullable=False),
        sa.Column("severity", sa.String(length=8), nullable=False),
        sa.Column(
            "expert_signoff",
            sa.JSON().with_variant(postgresql.JSONB(astext_type=sa.Text()), "postgresql"),
            nullable=True,
        ),
        sa.Column("rev_state", sa.String(length=32), nullable=False),
        sa.Column("reason", sa.Text(), nullable=False),
        sa.Column("created_by", sa.String(length=128), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint("rev_state IN ('draft','published')", name="ck_kb_rule_state"),
        sa.CheckConstraint("severity IN ('info','warn','block')", name="ck_kb_rule_severity"),
        sa.CheckConstraint(
            "status IN ('VERIFIED','REFERENCE ONLY','REJECTED')", name="ck_kb_rule_status"
        ),
        sa.PrimaryKeyConstraint("rule_revision_id"),
    )
    op.create_index(
        op.f("ix_kb_rule_revision_rule_id"), "kb_rule_revision", ["rule_id"], unique=False
    )
    op.create_table(
        "kb_term_relation_revision",
        sa.Column("relation_revision_id", sa.String(length=200), nullable=False),
        sa.Column("relation_id", sa.String(length=160), nullable=False),
        sa.Column("term_a", sa.String(length=120), nullable=False),
        sa.Column("term_b", sa.String(length=120), nullable=False),
        sa.Column("relation", sa.String(length=24), nullable=False),
        sa.Column("context", sa.Text(), nullable=True),
        sa.Column("note", sa.Text(), nullable=True),
        sa.Column("rev_state", sa.String(length=32), nullable=False),
        sa.Column("reason", sa.Text(), nullable=False),
        sa.Column("created_by", sa.String(length=128), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "relation IN ('synonym','false_equivalent','ambiguous','broader','narrower')",
            name="ck_kb_term_relation_kind",
        ),
        sa.CheckConstraint("rev_state IN ('draft','published')", name="ck_kb_term_relation_state"),
        sa.PrimaryKeyConstraint("relation_revision_id"),
    )
    op.create_index(
        op.f("ix_kb_term_relation_revision_relation_id"),
        "kb_term_relation_revision",
        ["relation_id"],
        unique=False,
    )
    op.create_table(
        "kb_validation_profile_revision",
        sa.Column("profile_revision_id", sa.String(length=120), nullable=False),
        sa.Column("profile_id", sa.String(length=80), nullable=False),
        sa.Column("method", sa.String(length=40), nullable=False),
        sa.Column(
            "params",
            sa.JSON().with_variant(postgresql.JSONB(astext_type=sa.Text()), "postgresql"),
            nullable=False,
        ),
        sa.Column("rev_state", sa.String(length=32), nullable=False),
        sa.Column("reason", sa.Text(), nullable=False),
        sa.Column("created_by", sa.String(length=128), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint("rev_state IN ('draft','published')", name="ck_kb_profile_state"),
        sa.PrimaryKeyConstraint("profile_revision_id"),
    )
    op.create_index(
        op.f("ix_kb_validation_profile_revision_profile_id"),
        "kb_validation_profile_revision",
        ["profile_id"],
        unique=False,
    )
    op.create_table(
        "kb_active_release",
        sa.Column("slot", sa.String(length=32), nullable=False),
        sa.Column("release_id", sa.String(length=80), nullable=False),
        sa.Column(
            "changed_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("changed_by", sa.String(length=128), nullable=False),
        sa.Column("reason", sa.Text(), nullable=False),
        sa.ForeignKeyConstraint(["release_id"], ["kb_release.release_id"], ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("slot"),
    )
    op.create_table(
        "kb_active_release_log",
        sa.Column("log_id", sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column("slot", sa.String(length=32), nullable=False),
        sa.Column("release_id", sa.String(length=80), nullable=False),
        sa.Column(
            "changed_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("changed_by", sa.String(length=128), nullable=False),
        sa.Column("reason", sa.Text(), nullable=False),
        sa.ForeignKeyConstraint(["release_id"], ["kb_release.release_id"], ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("log_id"),
    )
    op.create_table(
        "kb_claim",
        sa.Column("claim_id", sa.String(length=200), nullable=False),
        sa.Column("entity_id", sa.String(length=160), nullable=False),
        sa.Column("attribute_id", sa.String(length=80), nullable=False),
        sa.Column("scope_key", sa.Text(), nullable=False),
        sa.ForeignKeyConstraint(
            ["attribute_id"], ["kb_attribute.attribute_id"], ondelete="RESTRICT"
        ),
        sa.ForeignKeyConstraint(["entity_id"], ["kb_entity.entity_id"], ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("claim_id"),
        sa.UniqueConstraint("entity_id", "attribute_id", "scope_key", name="uq_kb_claim_identity"),
    )
    op.create_table(
        "kb_release_artifact",
        sa.Column("release_id", sa.String(length=80), nullable=False),
        sa.Column("object_kind", sa.String(length=24), nullable=False),
        sa.Column("object_id", sa.String(length=200), nullable=False),
        sa.Column("object_revision_id", sa.String(length=200), nullable=False),
        sa.Column("content_hash", sa.String(length=64), nullable=False),
        sa.CheckConstraint(
            "object_kind IN ('term','term_relation','rule','policy','evidence',"
            "'validation_profile')",
            name="ck_kb_release_artifact_kind",
        ),
        sa.ForeignKeyConstraint(["release_id"], ["kb_release.release_id"], ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("release_id", "object_kind", "object_id"),
    )
    op.create_table(
        "kb_release_retirement",
        sa.Column("release_id", sa.String(length=80), nullable=False),
        sa.Column(
            "retired_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("retired_by", sa.String(length=128), nullable=False),
        sa.Column("reason", sa.Text(), nullable=False),
        sa.ForeignKeyConstraint(["release_id"], ["kb_release.release_id"], ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("release_id"),
    )
    op.create_table(
        "kb_term_revision",
        sa.Column("term_revision_id", sa.String(length=160), nullable=False),
        sa.Column("term_id", sa.String(length=120), nullable=False),
        sa.Column("entity_id", sa.String(length=160), nullable=False),
        sa.Column("lang", sa.String(length=2), nullable=False),
        sa.Column("text", sa.Text(), nullable=False),
        sa.Column("normalized_form", sa.Text(), nullable=False),
        sa.Column("kind", sa.String(length=16), nullable=False),
        sa.Column("is_preferred", sa.Boolean(), nullable=False),
        sa.Column("context", sa.Text(), nullable=True),
        sa.Column("review_status", sa.String(length=16), nullable=False),
        sa.Column("review_note", sa.Text(), nullable=True),
        sa.Column("rev_state", sa.String(length=32), nullable=False),
        sa.Column("reason", sa.Text(), nullable=False),
        sa.Column("created_by", sa.String(length=128), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "kind IN ('name','synonym','jargon','translation')", name="ck_kb_term_kind"
        ),
        sa.CheckConstraint("lang IN ('ru','en')", name="ck_kb_term_lang"),
        sa.CheckConstraint(
            "review_status IN ('curated','source_match','unreviewed')", name="ck_kb_term_review"
        ),
        sa.CheckConstraint("rev_state IN ('draft','published')", name="ck_kb_term_state"),
        sa.ForeignKeyConstraint(["entity_id"], ["kb_entity.entity_id"], ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("term_revision_id"),
    )
    op.create_index(
        op.f("ix_kb_term_revision_normalized_form"),
        "kb_term_revision",
        ["normalized_form"],
        unique=False,
    )
    op.create_index(
        op.f("ix_kb_term_revision_term_id"), "kb_term_revision", ["term_id"], unique=False
    )
    op.create_table(
        "kb_claim_revision",
        sa.Column("revision_id", sa.String(length=200), nullable=False),
        sa.Column("claim_id", sa.String(length=200), nullable=False),
        sa.Column(
            "value",
            sa.JSON().with_variant(postgresql.JSONB(astext_type=sa.Text()), "postgresql"),
            nullable=False,
        ),
        sa.Column("value_kind", sa.String(length=16), nullable=False),
        sa.Column("unit", sa.String(length=32), nullable=True),
        sa.Column(
            "scope",
            sa.JSON().with_variant(postgresql.JSONB(astext_type=sa.Text()), "postgresql"),
            nullable=False,
        ),
        sa.Column("status", sa.String(length=32), nullable=False),
        sa.Column("permission_code", sa.String(length=64), nullable=False),
        sa.Column(
            "qualification",
            sa.JSON().with_variant(postgresql.JSONB(astext_type=sa.Text()), "postgresql"),
            nullable=False,
        ),
        sa.Column("rev_state", sa.String(length=32), nullable=False),
        sa.Column("reason", sa.Text(), nullable=False),
        sa.Column("created_by", sa.String(length=128), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint("rev_state IN ('draft','published')", name="ck_kb_claim_revision_state"),
        sa.CheckConstraint(
            "status IN ('VERIFIED','REFERENCE ONLY','REJECTED')", name="ck_kb_claim_status"
        ),
        sa.CheckConstraint(
            "value_kind IN ('exact','source_range','approximate','derived','text')",
            name="ck_kb_claim_value_kind",
        ),
        sa.ForeignKeyConstraint(["claim_id"], ["kb_claim.claim_id"], ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("revision_id"),
        sa.UniqueConstraint("revision_id", "claim_id", name="uq_kb_claim_revision_claim"),
    )
    op.create_index(
        op.f("ix_kb_claim_revision_claim_id"), "kb_claim_revision", ["claim_id"], unique=False
    )
    op.create_table(
        "kb_claim_evidence",
        sa.Column("revision_id", sa.String(length=200), nullable=False),
        sa.Column("ev_revision_id", sa.String(length=120), nullable=False),
        sa.Column("role", sa.String(length=16), nullable=False),
        sa.Column("check_id", sa.String(length=40), nullable=True),
        sa.Column(
            "source_value",
            sa.JSON().with_variant(postgresql.JSONB(astext_type=sa.Text()), "postgresql"),
            nullable=True,
        ),
        sa.Column(
            "verified_scope",
            sa.JSON().with_variant(postgresql.JSONB(astext_type=sa.Text()), "postgresql"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "role IN ('supports','contradicts','context')", name="ck_kb_claim_evidence_role"
        ),
        sa.ForeignKeyConstraint(
            ["ev_revision_id"], ["kb_evidence_revision.ev_revision_id"], ondelete="RESTRICT"
        ),
        sa.ForeignKeyConstraint(
            ["revision_id"], ["kb_claim_revision.revision_id"], ondelete="RESTRICT"
        ),
        sa.PrimaryKeyConstraint("revision_id", "ev_revision_id", "role"),
    )
    op.create_table(
        "kb_release_claim",
        sa.Column("release_id", sa.String(length=80), nullable=False),
        sa.Column("claim_id", sa.String(length=200), nullable=False),
        sa.Column("revision_id", sa.String(length=200), nullable=False),
        sa.ForeignKeyConstraint(["release_id"], ["kb_release.release_id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(
            ["revision_id", "claim_id"],
            ["kb_claim_revision.revision_id", "kb_claim_revision.claim_id"],
            name="fk_kb_release_claim_revision",
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("release_id", "claim_id"),
    )
    op.create_table(
        "kb_release_seal",
        sa.Column(
            "release_id", sa.String(80), sa.ForeignKey("kb_release.release_id"), primary_key=True
        ),
        sa.Column(
            "provenance", sa.JSON().with_variant(postgresql.JSONB(), "postgresql"), nullable=False
        ),
    )
    op.create_table(
        "kb_release_legacy",
        sa.Column(
            "release_id", sa.String(80), sa.ForeignKey("kb_release.release_id"), primary_key=True
        ),
        sa.Column("legacy_k_id", sa.String(16), primary_key=True),
        sa.Column("target_kind", sa.String(16), primary_key=True),
        sa.Column("target_id", sa.String(200), primary_key=True),
        sa.Column("mapping_type", sa.String(16), nullable=False),
        sa.Column("explanation", sa.Text(), nullable=False),
        sa.Column("source_version", sa.String(16), nullable=False),
    )
    op.execute(TRIGGER_SQL)
    op.execute("""
CREATE FUNCTION kb_membership_before_seal() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  PERFORM 1 FROM kb_release WHERE release_id = NEW.release_id FOR UPDATE;
  IF EXISTS (SELECT 1 FROM kb_release_seal WHERE release_id = NEW.release_id) THEN
    RAISE EXCEPTION 'kb: sealed release membership is immutable';
  END IF;
  RETURN NEW;
END; $$;
CREATE FUNCTION kb_validate_seal() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE release_row kb_release%ROWTYPE; counts jsonb;
BEGIN
  SELECT * INTO release_row FROM kb_release WHERE release_id = NEW.release_id FOR UPDATE;
  IF EXISTS (
    SELECT 1 FROM kb_release_claim m
    LEFT JOIN kb_claim_revision r ON r.revision_id = m.revision_id AND r.claim_id = m.claim_id
    WHERE m.release_id = NEW.release_id AND r.rev_state IS DISTINCT FROM 'published'
  ) THEN
    RAISE EXCEPTION 'kb: release claim must reference its immutable published revision';
  END IF;
  -- Polymorphic artifact membership has no ordinary foreign key. Check both the
  -- revision and its stable object identity for every kind, including reused revisions.
  -- Published rows already reject UPDATE/DELETE; a draft can never satisfy this check.
  IF EXISTS (
    SELECT 1 FROM kb_release_artifact m LEFT JOIN (
      SELECT 'evidence' AS kind, ev_id AS object_id, ev_revision_id AS revision_id, rev_state
        FROM kb_evidence_revision
      UNION ALL SELECT 'policy', permission_code, policy_revision_id, rev_state
        FROM kb_policy_revision
      UNION ALL SELECT 'validation_profile', profile_id, profile_revision_id, rev_state
        FROM kb_validation_profile_revision
      UNION ALL SELECT 'term', term_id, term_revision_id, rev_state FROM kb_term_revision
      UNION ALL SELECT 'term_relation', relation_id, relation_revision_id, rev_state
        FROM kb_term_relation_revision
      UNION ALL SELECT 'rule', rule_id, rule_revision_id, rev_state FROM kb_rule_revision
    ) r ON r.kind = m.object_kind AND r.object_id = m.object_id
        AND r.revision_id = m.object_revision_id
    WHERE m.release_id = NEW.release_id AND r.rev_state IS DISTINCT FROM 'published'
  ) THEN
    RAISE EXCEPTION 'kb: release artifact must reference its immutable published revision';
  END IF;
  IF EXISTS (
    SELECT 1 FROM kb_release_claim m JOIN kb_claim_evidence e ON e.revision_id = m.revision_id
    WHERE m.release_id = NEW.release_id AND NOT EXISTS (
      SELECT 1 FROM kb_release_artifact a WHERE a.release_id = NEW.release_id
        AND a.object_kind = 'evidence' AND a.object_revision_id = e.ev_revision_id
    )
  ) THEN
    RAISE EXCEPTION 'kb: claim evidence must belong to the same sealed release';
  END IF;
  IF (SELECT count(*) FROM kb_release_claim WHERE release_id = NEW.release_id)
       IS DISTINCT FROM (release_row.manifest->>'claims')::integer THEN
    RAISE EXCEPTION 'kb: incomplete release claim membership';
  END IF;
  SELECT jsonb_object_agg(kind, n) INTO counts FROM (
    SELECT kind, (SELECT count(*) FROM kb_release_artifact a WHERE a.release_id = NEW.release_id
                 AND a.object_kind = kind) AS n
    FROM unnest(ARRAY['term','term_relation','rule','policy','evidence',
                      'validation_profile']) AS kind) x;
  IF counts IS DISTINCT FROM release_row.manifest->'artifacts'
     OR (release_row.manifest->>'checksum') IS DISTINCT FROM release_row.checksum
     OR (NEW.provenance->'release'->'manifest') IS DISTINCT FROM release_row.manifest THEN
    RAISE EXCEPTION 'kb: release seal/manifest mismatch';
  END IF;
  RETURN NEW;
END; $$;
CREATE TRIGGER kb_release_seal_valid BEFORE INSERT ON kb_release_seal
FOR EACH ROW EXECUTE FUNCTION kb_validate_seal();
CREATE FUNCTION kb_require_seal() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  IF NOT EXISTS (SELECT 1 FROM kb_release_seal WHERE release_id = NEW.release_id) THEN
    RAISE EXCEPTION 'kb: publication must atomically seal the release';
  END IF;
  RETURN NEW;
END; $$;
CREATE CONSTRAINT TRIGGER kb_publication_sealed AFTER INSERT ON kb_release
DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION kb_require_seal();
""")
    for table in ("kb_release_claim", "kb_release_artifact", "kb_release_legacy"):
        op.execute(
            f"CREATE TRIGGER {table}_sealed BEFORE INSERT ON {table} "
            "FOR EACH ROW EXECUTE FUNCTION kb_membership_before_seal()"
        )
    for table in REVISION_TABLES:
        op.execute(
            f"CREATE TRIGGER {table}_immutable BEFORE INSERT OR UPDATE OR DELETE ON {table} "
            "FOR EACH ROW EXECUTE FUNCTION kb_forbid_published_revision_change()"
        )
    for table in APPEND_ONLY_TABLES:
        op.execute(
            f"CREATE TRIGGER {table}_append_only BEFORE UPDATE OR DELETE ON {table} "
            "FOR EACH ROW EXECUTE FUNCTION kb_forbid_change()"
        )
    for table in (*REVISION_TABLES, *APPEND_ONLY_TABLES, "kb_claim_evidence"):
        op.execute(
            f"CREATE TRIGGER {table}_no_truncate BEFORE TRUNCATE ON {table} "
            "FOR EACH STATEMENT EXECUTE FUNCTION kb_forbid_change()"
        )
    op.execute(
        "CREATE INDEX ix_kb_entity_search ON kb_entity USING gin "
        "(to_tsvector('simple', coalesce(label_ru, '') || ' ' || coalesce(label_en, '')))"
    )
    op.execute(
        "CREATE INDEX ix_kb_claim_search ON kb_claim_revision USING gin "
        "(to_tsvector('simple', coalesce(value->>'text_ru', '') || ' ' || "
        "coalesce(value->>'text_en', '')))"
    )
    op.execute(ROLE_SQL)
    op.execute(ENTITY_READER_SQL)
    for table in ALL_TABLES:
        op.execute(f"GRANT SELECT ON {table} TO kb_reader")
        op.execute(f"GRANT SELECT, INSERT, UPDATE, DELETE ON {table} TO kb_admin")
        op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
        op.execute(
            f"CREATE POLICY kb_published_read ON {table} FOR SELECT TO kb_reader "
            f"USING ({READER_POLICIES[table]})"
        )
        op.execute(
            f"CREATE POLICY kb_admin_write ON {table} TO kb_admin USING (true) WITH CHECK (true)"
        )
    op.execute(
        "GRANT USAGE ON SEQUENCE kb_change_log_change_id_seq, "
        "kb_active_release_log_log_id_seq TO kb_admin"
    )
    # ### end Alembic commands ###


def downgrade() -> None:
    bind = op.get_bind()
    if bind.execute(sa.text("SELECT EXISTS (SELECT 1 FROM kb_release)")).scalar():
        # Published releases are history pinned by sessions; never destroy them here.
        raise RuntimeError("kb downgrade refused: published releases exist; needs retention plan")
    # Remove cross-table policy dependencies before dropping their referenced tables.
    for table in ALL_TABLES:
        op.execute(f"DROP POLICY kb_published_read ON {table}")
        op.execute(f"DROP POLICY kb_admin_write ON {table}")
    op.execute("DROP FUNCTION kb_published_entity_ids()")
    # Cluster-wide roles kb_reader/kb_admin are kept: other schemas may still use them.
    op.drop_table("kb_release_seal")
    op.drop_table("kb_release_legacy")
    op.drop_table("kb_release_claim")
    op.drop_table("kb_claim_evidence")
    op.drop_index(op.f("ix_kb_claim_revision_claim_id"), table_name="kb_claim_revision")
    op.drop_table("kb_claim_revision")
    op.drop_index(op.f("ix_kb_term_revision_term_id"), table_name="kb_term_revision")
    op.drop_index(op.f("ix_kb_term_revision_normalized_form"), table_name="kb_term_revision")
    op.drop_table("kb_term_revision")
    op.drop_table("kb_release_retirement")
    op.drop_table("kb_release_artifact")
    op.drop_table("kb_claim")
    op.drop_table("kb_active_release_log")
    op.drop_table("kb_active_release")
    op.drop_index(
        op.f("ix_kb_validation_profile_revision_profile_id"),
        table_name="kb_validation_profile_revision",
    )
    op.drop_table("kb_validation_profile_revision")
    op.drop_index(
        op.f("ix_kb_term_relation_revision_relation_id"), table_name="kb_term_relation_revision"
    )
    op.drop_table("kb_term_relation_revision")
    op.drop_index(op.f("ix_kb_rule_revision_rule_id"), table_name="kb_rule_revision")
    op.drop_table("kb_rule_revision")
    op.drop_table("kb_release")
    op.drop_index(op.f("ix_kb_policy_revision_permission_code"), table_name="kb_policy_revision")
    op.drop_table("kb_policy_revision")
    op.drop_table("kb_legacy_map")
    op.drop_index(op.f("ix_kb_evidence_revision_ev_id"), table_name="kb_evidence_revision")
    op.drop_table("kb_evidence_revision")
    op.drop_table("kb_entity")
    op.drop_table("kb_change_log")
    op.drop_table("kb_caller")
    op.drop_table("kb_attribute")
    for name in (
        "kb_membership_before_seal",
        "kb_require_seal",
        "kb_validate_seal",
        "kb_forbid_published_revision_change",
        "kb_forbid_change",
        "kb_forbid_published_evidence_link",
        "kb_log_active_release",
        "kb_forbid_active_release_delete",
    ):
        op.execute(f"DROP FUNCTION {name}()")
    # ### end Alembic commands ###
