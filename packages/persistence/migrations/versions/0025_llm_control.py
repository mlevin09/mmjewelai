"""Single-active LLM control, stacked after Knowledge migration 0024 (PR193)."""

import sqlalchemy as sa
from alembic import op

revision = "0025_llm_control"
down_revision = "0024_knowledge_kb_foundation"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("""
CREATE TABLE llm_environment (
	environment VARCHAR(32) NOT NULL,
	revision UUID NOT NULL,
	registry_hash VARCHAR(64) NOT NULL,
	selected VARCHAR(64),
	serving VARCHAR(64),
	requested VARCHAR(64),
	state VARCHAR(16) NOT NULL,
	fence INTEGER NOT NULL,
	transition_id UUID,
	operator_id UUID,
	request_revision UUID,
	claim UUID,
	claim_until TIMESTAMP WITH TIME ZONE,
	failure VARCHAR(64),
	updated_at TIMESTAMP WITH TIME ZONE NOT NULL,
	PRIMARY KEY (environment),
	CONSTRAINT ck_llm_state CHECK (state IN ('disabled','ready','switching','failed'))
)

;

CREATE TABLE llm_activation_audit (
	audit_id UUID NOT NULL,
	environment VARCHAR(32) NOT NULL,
	operator_id UUID,
	previous VARCHAR(64),
	requested VARCHAR(64),
	transition_id UUID,
	revision UUID NOT NULL,
	outcome VARCHAR(32) NOT NULL,
	failure VARCHAR(64),
	created_at TIMESTAMP WITH TIME ZONE NOT NULL,
	PRIMARY KEY (audit_id),
	FOREIGN KEY(environment) REFERENCES llm_environment (environment)
)

;

CREATE TABLE llm_inference_lease (
	lease_id UUID NOT NULL,
	environment VARCHAR(32) NOT NULL,
	profile_id VARCHAR(64) NOT NULL,
	fence INTEGER NOT NULL,
	expires_at TIMESTAMP WITH TIME ZONE NOT NULL,
	PRIMARY KEY (lease_id),
	FOREIGN KEY(environment) REFERENCES llm_environment (environment)
)

;
CREATE FUNCTION llm_audit_immutable() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN RAISE EXCEPTION 'LLM activation audit is append-only'; END; $$;
CREATE TRIGGER llm_audit_immutable BEFORE UPDATE OR DELETE ON llm_activation_audit
FOR EACH ROW EXECUTE FUNCTION llm_audit_immutable();
""")


def downgrade():
    if op.get_bind().scalar(sa.text("SELECT 1 FROM llm_environment LIMIT 1")):
        raise RuntimeError(
            "Retained LLM control/audit requires reviewed retention before downgrade"
        )
    op.drop_table("llm_inference_lease")
    op.drop_table("llm_activation_audit")
    op.drop_table("llm_environment")
    op.execute("DROP FUNCTION llm_audit_immutable()")
