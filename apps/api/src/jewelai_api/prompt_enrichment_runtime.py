"""KB2 session composition and explicit retirement of Knowledge1 workflows.

Stored old records and contracts remain intact. Their execution/replay is retired;
this facade never imports or loads a Knowledge1 runtime package. ST01 contract3
and ST02 are the only active conversational entrypoints in this composition.
"""

from copy import copy

from jewelai_persistence import NotFoundError, OwnershipMismatchError

from .artifacts import ArtifactConfigurationError, bind_runtime_roles, session_runtime_artifacts
from .kb2_runtime import RetiredKnowledgeContract
from .prompt_enrichment_contracts import (
    InitialEnrichmentRequest as InitialEnrichmentRequest,
)
from .prompt_enrichment_contracts import (
    InitialEnrichmentRequestV2 as InitialEnrichmentRequestV2,
)
from .prompt_enrichment_contracts import (
    InitialEnrichmentRuntimeResult as InitialEnrichmentRuntimeResult,
)
from .prompt_enrichment_contracts import (
    InitialEnrichmentRuntimeResultV2 as InitialEnrichmentRuntimeResultV2,
)
from .prompt_enrichment_contracts import (
    PersistedClarificationAnswerRequest as PersistedClarificationAnswerRequest,
)
from .prompt_enrichment_contracts import (
    PersistedClarificationAnswerRequestV2 as PersistedClarificationAnswerRequestV2,
)
from .prompt_enrichment_contracts import (
    PersistedUserCorrectionRequest as PersistedUserCorrectionRequest,
)
from .prompt_enrichment_contracts import (
    PersistedUserCorrectionRequestV2 as PersistedUserCorrectionRequestV2,
)
from .prompt_enrichment_contracts import (
    PromptEnrichmentRuntimeError as PromptEnrichmentRuntimeError,
)
from .prompt_enrichment_contracts import (
    PromptEnrichmentRuntimeErrorCode as PromptEnrichmentRuntimeErrorCode,
)
from .prompt_enrichment_contracts import (
    PromptEnrichmentWorkflowState as PromptEnrichmentWorkflowState,
)
from .prompt_enrichment_contracts import (
    PromptEnrichmentWorkflowStateV2 as PromptEnrichmentWorkflowStateV2,
)
from .prompt_enrichment_contracts import (
    PromptEnrichmentWorkflowStatus as PromptEnrichmentWorkflowStatus,
)
from .prompt_enrichment_contracts import (
    _decision_lineage as _decision_lineage,
)
from .prompt_enrichment_contracts import (
    _workflow_status as _workflow_status,
)


class PromptEnrichmentRuntimeService:
    def __init__(
        self,
        repository,
        artifacts,
        *,
        clock,
        uuid_factory,
        continuation_enabled=False,
        first_turn_knowledge=None,
    ):
        self.repository = repository
        self.artifacts = artifacts
        self._clock = clock
        self._uuid = uuid_factory
        self.continuation_enabled = continuation_enabled
        self.first_turn_knowledge = first_turn_knowledge

    def _for_session(self, session_id, organization_id, *, repository=None):
        repository = repository or self.repository
        try:
            session = repository.get_design_session(session_id, organization_id)
            artifacts = session_runtime_artifacts(self.artifacts, session)
            if repository is not self.repository:
                artifacts = bind_runtime_roles(artifacts, repository.current_role_registry)
        except (NotFoundError, OwnershipMismatchError) as exc:
            raise PromptEnrichmentRuntimeError(
                PromptEnrichmentRuntimeErrorCode.SESSION_NOT_FOUND,
                "Session was not found in organization scope",
            ) from exc
        except ArtifactConfigurationError as exc:
            raise PromptEnrichmentRuntimeError(
                PromptEnrichmentRuntimeErrorCode.ARTIFACT_MISMATCH,
                "Pinned session artifacts are unavailable or inconsistent",
            ) from exc
        if artifacts is self.artifacts:
            return self
        bound = copy(self)
        bound.artifacts = artifacts
        bound.repository = repository
        return bound

    @property
    def _is_f04(self):
        return (self.artifacts.versions.questions, self.artifacts.versions.rules) == (
            "2.0.0",
            "2.0.0",
        )

    def _require_native_workflow(self, session_id, organization_id, *, repository=None):
        from .kb2_runtime import RetiredKnowledgeContract

        (repository or self.repository).get_design_session(session_id, organization_id)
        raise RetiredKnowledgeContract(
            "This retained workflow uses retired Knowledge 1.x; no records were changed"
        )

    def _retired_request(self, request, *args, **kwargs):
        self._require_native_workflow(request.session_id, request.organization_id)

    start_initial_message = _retired_request

    def apply_scoped_user_correction(self, organization_id, correction):
        self._require_native_workflow(correction.session_id, organization_id)

    def apply_persisted_user_correction(self, organization_id, request):
        self._require_native_workflow(request.session_id, organization_id)

    def record_clarification_answer(self, organization_id, plan, answer, *, answer_record_id=None):
        self._require_native_workflow(answer.session_id, organization_id)

    def record_persisted_clarification_answer(self, organization_id, request):
        self._require_native_workflow(request.session_id, organization_id)

    def get_current_state(self, session_id, organization_id, *args, **kwargs):
        self._require_native_workflow(session_id, organization_id)

    restore_clarification_plan = get_current_state
    resume_clarification = get_current_state
    build_current_internal_final_prompt_handoff = get_current_state

    def build_preparation_source(self, repository, session_id, organization_id):
        self._require_native_workflow(session_id, organization_id, repository=repository)

    def _load_release(self):
        raise RetiredKnowledgeContract("Knowledge1 runtime loading is retired")


def _retired_proof(*args, **kwargs):
    raise RetiredKnowledgeContract(
        "Historical Knowledge1 proof is retained but execution is retired"
    )


# Import compatibility for retired internal modules only; no old proof is evaluated.
build_final_prompt_snapshot = _retired_proof
_verified_native_answer_lineage = _retired_proof
_correction_blocks_from_verified_source = _retired_proof
_answer_discharges_question = _retired_proof
