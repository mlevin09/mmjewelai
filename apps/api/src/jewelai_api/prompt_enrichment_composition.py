"""KB2-only composition; no filesystem Knowledge release is loaded at boot."""

from datetime import UTC, datetime
from enum import StrEnum
from uuid import uuid4

from .prompt_enrichment_runtime import PromptEnrichmentRuntimeService


class PromptEnrichmentCompositionErrorCode(StrEnum):
    EVIDENCE_UNAVAILABLE = "evidence_unavailable"
    EVIDENCE_INVALID = "evidence_invalid"
    RELEASE_NOT_QUALIFIED = "release_not_qualified"


class PromptEnrichmentCompositionError(RuntimeError):
    def __init__(self, code, detail):
        super().__init__(detail)
        self.code = code


def compose_prompt_enrichment_runtime(
    config, repository, artifacts, *, clock=None, uuid_factory=None
):
    if config.knowledge_contract_version != "2.0.0":
        raise PromptEnrichmentCompositionError(
            PromptEnrichmentCompositionErrorCode.RELEASE_NOT_QUALIFIED,
            "Only published PostgreSQL Knowledge 2.0 is supported",
        )
    return PromptEnrichmentRuntimeService(
        repository,
        artifacts,
        clock=clock or (lambda: datetime.now(UTC)),
        uuid_factory=uuid_factory or uuid4,
    )
