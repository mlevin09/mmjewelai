"""Frozen schema1 receipt DTOs; Knowledge1 write/read execution is retired."""

from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID

from jewelai_domain.clarification_state import Sha256, StrictEvidenceModel
from jewelai_domain.knowledge_record_binding import KnowledgeReleaseBinding
from jewelai_domain.retired_knowledge import retired_knowledge
from pydantic import StringConstraints

CONTRACT = "jewelai.st01.first-turn/1.0.0"


class FirstTurnRequest(StrictEvidenceModel):
    schema_version: Literal["1.0.0"]
    message_id: UUID
    expected_revision_id: UUID


class FirstTurnMessageRequest(StrictEvidenceModel):
    """Opt-in raw source, bounded by the current Parser's 2,000-character limit."""

    schema_version: Literal["1.0.0"]
    expected_revision_id: UUID
    content: Annotated[
        str, StringConstraints(strict=True, min_length=1, max_length=2000, pattern=r"\S")
    ]


class CreationFact(StrictEvidenceModel):
    target: Literal["jewelry_type", "metal.material", "metal.color"]
    value: str
    candidate_id: str
    start: int
    end: int
    text: str
    mapping_ids: tuple[str, ...]


class FirstTurnEvidence(StrictEvidenceModel):
    contract_version: Literal["jewelai.st01.first-turn/1.0.0"] = CONTRACT
    organization_id: UUID
    session_id: UUID
    message_id: UUID
    message_sha256: Sha256
    parent_revision_id: UUID
    result_revision_id: UUID
    enrichment_cycle_id: UUID
    parser_version: Literal["1.3.0"]
    parse_sha256: Sha256
    knowledge_binding: KnowledgeReleaseBinding
    selection_eligible: bool
    facts: tuple[CreationFact, ...]


class FirstTurnReceipt(StrictEvidenceModel):
    schema_version: Literal["1.0.0"] = "1.0.0"
    binding: FirstTurnEvidence
    reply_origin: Literal["deterministic_fallback"] = "deterministic_fallback"
    reply_text: str
    created_at: datetime
    content_hash: Sha256


class FirstTurnRead(StrictEvidenceModel):
    schema_version: Literal["1.0.0"] = "1.0.0"
    receipt: FirstTurnReceipt
    is_current_revision: bool
    current_revision_id: UUID


def save_message(service, sid, oid, request):
    service._require_native_workflow(sid, oid)


def start(service, sid, oid, request):
    service._require_native_workflow(sid, oid)


def read(service, sid, oid):
    service._require_native_workflow(sid, oid)


creation_body_ownership = retired_knowledge
