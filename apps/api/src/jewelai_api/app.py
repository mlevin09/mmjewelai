"""FastAPI app factory and thin HTTP routing boundary."""

import asyncio
import json
import os
from collections.abc import Callable
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from typing import Annotated, Literal
from uuid import UUID

from fastapi import Depends, FastAPI, File, Header, HTTPException, Request, Response, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from jewelai_assets import (
    AssetAccessContractError,
    AssetAccessUnavailableError,
    AssetContentType,
    AssetIngestionPolicy,
    AssetNotReadyError,
    PrivateObjectAccessSigner,
    PrivateObjectStore,
    SignedAssetReadAccess,
)
from jewelai_assets_gcs import GcsPrivateObjectAccessSigner, GcsPrivateObjectStore
from jewelai_auth import (
    AuthenticatedPrincipal,
    AuthenticationError,
    AuthenticationUnavailableError,
    AuthorizationDeniedError,
    LastOwnerError,
    MembershipConflictError,
    MembershipNotFoundError,
    TokenVerifier,
)
from jewelai_auth_identity_platform import IdentityPlatformTokenVerifier
from jewelai_auth_oidc import OidcJwtVerifier
from jewelai_domain import (
    ReferenceBinding,
    SchemaV1_1MigrationEligibility,
    UnknownRoleError,
    UnsupportedLocaleError,
    VisualizationVerificationResult,
)
from jewelai_domain.kb2_source import (
    Kb2Answer,
    Kb2Command,
    Kb2CommandResponse,
    Kb2Complete,
    Kb2CompletionRead,
    Kb2InlineAnswer,
    Kb2InlineCommand,
    Kb2InlineComplete,
    Kb2InlineResume,
    Kb2Output,
    Kb2Resume,
    Kb2State,
)
from jewelai_domain.models_v1_1 import DesignRevisionV1_1
from jewelai_generation_queue import GenerationTaskPublisher
from jewelai_generation_queue_gcp import CloudTasksGenerationPublisher
from jewelai_model_gateway import GenerationRun
from jewelai_parser import AnyParserProposal
from jewelai_persistence import (
    EnrichmentIntegrityError,
    GenerationRetryNotAllowedError,
    GenerationStateConflictError,
    NotFoundError,
    ReferenceBindingConflictError,
    ReferenceBindingIntegrityError,
    StaleRevisionError,
    VisualizationSelectionConflictError,
    VisualizationVerificationConflictError,
    VisualizationVerificationIntegrityError,
    create_database_engine,
    create_session_factory,
)
from jewelai_persistence.preparations import (
    PreparationConflictError,
    PreparationIntegrityError,
    PreparationStorageError,
)
from jewelai_persistence.repository import PersistenceRepository, SessionDeletionConflictError
from jewelai_prompts import GenerationPreparationError
from jewelai_prompts.final_prompt_v4 import CanonicalFinalPromptAssemblyV4
from jewelai_text_understanding_google import (
    GoogleTextUnderstandingAdapter,
    TextUnderstandingInvalidResponseError,
    TextUnderstandingRejectedError,
    TextUnderstandingTimeoutError,
    TextUnderstandingUnavailableError,
)
from pydantic import ValidationError
from sqlalchemy import Engine

from .artifacts import ArtifactConfigurationError, load_runtime_artifacts
from .clarification_f05 import (
    ContinuationCorrectionRequest,
    KeepReleaseAnswerRequest,
    KeepReleaseResumeRequest,
    NativeAnswerRequest,
    NativeResumeRequest,
)
from .clarification_v2 import (
    ClarificationAnswerRequestV2,
    CorrectionRequestV2,
    InitialRequestV2,
    ResumeRequest,
)
from .continuation_preview import (
    ContinuationCommandResponseV3,
    ContinuationReadError,
    ContinuationStateV3,
    read_preview,
)
from .generation import (
    GenerationProfileRegistry,
    NoVisualizationProfilesError,
    UnknownGenerationProfileError,
)
from .generation_preparations import GenerationPreparationService
from .middleware import (
    RequestBodyLimitMiddleware,
    RequestObservabilityMiddleware,
    configure_json_logger,
)
from .preparation_contracts import (
    GenerationPreparationRequest,
    GenerationPreparationRequestV2,
    GenerationPreparationSummary,
    GenerationPreparationSummaryV2,
)
from .prompt_enrichment_composition import compose_prompt_enrichment_runtime
from .prompt_enrichment_runtime import (
    InitialEnrichmentRequest,
    InitialEnrichmentRequestV2,
    PersistedClarificationAnswerRequest,
    PersistedClarificationAnswerRequestV2,
    PersistedUserCorrectionRequest,
    PersistedUserCorrectionRequestV2,
    PromptEnrichmentRuntimeError,
    PromptEnrichmentRuntimeErrorCode,
    PromptEnrichmentRuntimeService,
    PromptEnrichmentWorkflowState,
)
from .schemas import (
    AssetListResponse,
    AssetResponse,
    CreateAssetAccessRequest,
    CreateGenerationRunRequest,
    CreateMembershipRequest,
    CreateMessageRequest,
    CreateOrganizationRequest,
    CreateProjectRequest,
    CreatePromptRevisionRequest,
    CreateSessionRequest,
    CreateVisualizationIterationRequest,
    DictionaryOptionsResponse,
    EvaluateRequest,
    EvaluationResponse,
    GenerationRunListResponse,
    IterativeEditRequest,
    IterativeEditResponse,
    MembershipListResponse,
    MembershipResponse,
    MeResponse,
    MessageResponse,
    OrganizationResponse,
    ParserProposalRequest,
    ProjectListResponse,
    ProjectResponse,
    PromptEnrichmentAnswerRequest,
    PromptEnrichmentAnswerResponse,
    PromptEnrichmentAnswerResponseV2,
    PromptEnrichmentCorrectionRequest,
    PromptEnrichmentCorrectionResponse,
    PromptEnrichmentCorrectionResponseV2,
    PromptEnrichmentFinalOutputResponse,
    PromptEnrichmentFinalOutputResponseV3,
    PromptEnrichmentInitialRequest,
    PromptEnrichmentOptionResponse,
    PromptEnrichmentQuestionResponse,
    PromptEnrichmentResumeResponse,
    PromptEnrichmentStateResponse,
    PromptEnrichmentStateResponseV2,
    PromptRevisionListResponse,
    PromptRevisionResponse,
    ReferenceBindingListResponse,
    RetryGenerationRunRequest,
    RevisionListResponse,
    RevisionTransitionRequest,
    SessionListResponse,
    SessionResponse,
    TextIntakeRequest,
    TextIntakeResponse,
    UiCatalogResponse,
    UpdateMembershipRequest,
    UpgradeSchemaV1_1Request,
    VisualizationDecisionRequest,
    VisualizationIterationListResponse,
    VisualizationIterationResponse,
    VisualizationVerificationListResponse,
)
from .services import (
    AssetUploadUnavailableError,
    InvalidAssetUploadError,
    InvalidTransitionError,
    IterativeEditConflictError,
    LockedFieldConflictError,
    RuntimeService,
    SpecificationNotReadyError,
)
from .settings import RuntimeSettings
from .text_understanding import TextUnderstandingProvider

UPLOAD_READ_CHUNK_BYTES = 64 * 1024


class UnsupportedAssetMediaTypeError(ValueError):
    pass


class AssetTooLargeError(ValueError):
    pass


async def _strict_f04_request_body(request: Request):
    """Keep new evidence unambiguous without changing retained L wire handling."""
    duplicates = []
    constants = []

    def pairs(items):
        result = {}
        for key, value in items:
            if key in result:
                duplicates.append(key)
            result[key] = value
        return result

    try:
        value = json.loads(
            await request.body(),
            object_pairs_hook=pairs,
            parse_constant=lambda item: constants.append(item),
        )
    except (ValueError, UnicodeError):
        return  # Existing FastAPI syntax validation remains authoritative.
    if isinstance(value, dict) and value.get("schema_version") in {"3.0.0", "4.0.0"}:
        if duplicates or constants or len(await request.body()) > 1_048_576:
            raise ContinuationReadError(
                422, "invalid_continuation_request", "Invalid continuation JSON evidence"
            )
    if (
        isinstance(value, dict)
        and (value.get("schema_version") == "2.0.0" or request.url.path.endswith("/resume"))
        and (duplicates or constants)
    ):
        raise HTTPException(status_code=422, detail="Invalid typed F04 JSON evidence")


def create_app(
    settings: RuntimeSettings | None = None,
    *,
    engine: Engine | None = None,
    clock: Callable[[], datetime] | None = None,
    uuid_factory: Callable[[], UUID] | None = None,
    generation_profiles: GenerationProfileRegistry | None = None,
    token_verifier: TokenVerifier | None = None,
    asset_access_signer: PrivateObjectAccessSigner | None = None,
    asset_object_store: PrivateObjectStore | None = None,
    generation_task_publisher: GenerationTaskPublisher | None = None,
    text_understanding_provider: TextUnderstandingProvider | None = None,
    conversation_model=None,
    llm_runtime_controller=None,
    prompt_enrichment_service: PromptEnrichmentRuntimeService | None = None,
    completion_registry=None,
    role_registry=None,
    knowledge_http=None,
) -> FastAPI:
    settings = settings or RuntimeSettings.from_environment(
        require_oidc=token_verifier is None,
        require_asset_signer=asset_access_signer is None or asset_object_store is None,
        require_generation_publisher=generation_task_publisher is None,
    )
    if token_verifier is None:
        if settings.auth_provider == "identity_platform":
            if settings.identity_platform is None:
                raise ValueError(
                    "Identity Platform configuration is required when no token verifier is injected"
                )
            token_verifier = IdentityPlatformTokenVerifier(settings.identity_platform)
        else:
            if settings.oidc is None:
                raise ValueError(
                    "OIDC configuration is required when no token verifier is injected"
                )
            token_verifier = OidcJwtVerifier(settings.oidc)
    if asset_access_signer is None:
        if settings.asset_signing is None:
            raise ValueError(
                "GCS Asset signing configuration is required when no Asset access "
                "signer is injected"
            )
        asset_access_signer = GcsPrivateObjectAccessSigner(settings.asset_signing)
    if asset_object_store is None:
        if settings.asset_signing is None:
            raise ValueError(
                "GCS Asset storage configuration is required when no Asset object store is injected"
            )
        asset_object_store = GcsPrivateObjectStore(settings.asset_signing)
    if generation_task_publisher is None:
        if settings.generation_tasks is None:
            raise ValueError(
                "Cloud Tasks configuration is required when no generation publisher is injected"
            )
        generation_task_publisher = CloudTasksGenerationPublisher(settings.generation_tasks)
    owns_engine = engine is None
    engine = engine or create_database_engine(settings.database_url)
    from jewelai_persistence.roles import database_role_registry

    factory = create_session_factory(engine)
    repository = PersistenceRepository(factory)
    artifacts = load_runtime_artifacts(
        settings.repository_root,
        settings.artifacts,
        roles=role_registry if role_registry is not None else database_role_registry(factory),
    )
    if prompt_enrichment_service is None and settings.prompt_enrichment is not None:
        try:
            prompt_enrichment_service = compose_prompt_enrichment_runtime(
                settings.prompt_enrichment,
                repository,
                artifacts,
                clock=clock,
                uuid_factory=uuid_factory,
            )
        except Exception:
            if owns_engine:
                engine.dispose()
            raise
    configured_profiles = generation_profiles or GenerationProfileRegistry(
        settings.generation_profiles
    )
    if prompt_enrichment_service is not None:
        from jewelai_persistence.knowledge_kb import KnowledgeApi

        from .first_turn_knowledge import FirstTurnKnowledge

        prompt_enrichment_service.first_turn_knowledge = FirstTurnKnowledge(
            KnowledgeApi(factory, "semantic_orchestrator"),
            settings.first_turn_knowledge_release_id,
            settings.first_turn_knowledge_checksum,
        )
    # This retained Google adapter is only used after an owned generated Current
    # Visual exists; RuntimeService rejects pre-enrichment text-intake without a call.
    if text_understanding_provider is None and settings.text_understanding is not None:
        api_key = os.getenv("GOOGLE_GENERATIVE_LANGUAGE_API_KEY")
        if not api_key:
            raise ValueError(
                "GOOGLE_GENERATIVE_LANGUAGE_API_KEY is required when text understanding is enabled"
            )
        text_understanding_provider = GoogleTextUnderstandingAdapter(
            settings.text_understanding,
            api_key=api_key,
        )
    if (
        not settings.llm_control_enabled
        and conversation_model is None
        and settings.conversation is not None
    ):
        from .conversation_profiles import compose_conversation_model

        conversation_model = compose_conversation_model(settings.conversation)

    llm_control = None
    fixed_profile = os.getenv("LLM_FIXED_PROFILE_JSON")
    if fixed_profile and (
        not settings.llm_control_enabled
        or settings.conversation is not None
        or conversation_model is not None
        or settings.llm_controller_endpoint is not None
        or llm_runtime_controller is not None
    ):
        raise ValueError("Fixed Qwen requires shared control without another runtime authority")
    if settings.llm_control_enabled:
        from .llm_admin import LlmAdminControl
        from .llm_controller import HttpsRuntimeController

        if llm_runtime_controller is None and settings.llm_controller_endpoint:
            llm_runtime_controller = HttpsRuntimeController(
                settings.llm_controller_endpoint, settings.llm_controller_endpoint
            )
        fixed = None
        if fixed_profile:
            from .llm_fixed import FixedProfile

            fixed = FixedProfile.load(
                settings.llm_registry_json, fixed_profile, environment=settings.environment
            )
        llm_control = LlmAdminControl(
            factory,
            settings.environment,
            settings.llm_registry_json,
            llm_runtime_controller,
            fixed=fixed,
            initialize_authority=settings.preprod_authority_observer_id is None,
        )

    service = RuntimeService(
        repository,
        artifacts,
        studio_role_ids=settings.studio_role_ids,
        clock=clock,
        uuid_factory=uuid_factory,
        generation_profiles=configured_profiles,
        asset_access_signer=asset_access_signer,
        asset_object_store=asset_object_store,
        asset_ingestion_policy=AssetIngestionPolicy(max_bytes=settings.asset_upload_max_bytes),
        generation_task_publisher=generation_task_publisher,
        text_understanding_provider=text_understanding_provider,
    )

    @asynccontextmanager
    async def lifespan(_):
        stop = asyncio.Event()

        async def reconcile():
            from jewelai_persistence.llm_control import ControlUnavailable
            from sqlalchemy.exc import SQLAlchemyError

            while not stop.is_set():
                try:
                    await asyncio.to_thread(llm_control.advance)
                except (SQLAlchemyError, ControlUnavailable):
                    pass  # Storage outage never clears the durable inference fence.
                try:
                    await asyncio.wait_for(stop.wait(), timeout=2)
                except TimeoutError:
                    pass

        task = (
            asyncio.create_task(reconcile())
            if llm_control
            and llm_control.available
            and not llm_control.fixed
            and settings.preprod_authority_observer_id is None
            else None
        )
        try:
            yield
        finally:
            stop.set()
            if task:
                await task

    app = FastAPI(title="JewelAI V2 API", version="1.0.0", lifespan=lifespan)
    preparation_service = GenerationPreparationService(repository, prompt_enrichment_service)

    @app.exception_handler(PreparationConflictError)
    async def preparation_conflict_handler(_, exc):
        return JSONResponse(
            status_code=409, content={"error": exc.code, "detail": "Preparation state conflict"}
        )

    @app.exception_handler(PreparationIntegrityError)
    async def preparation_integrity_handler(_, exc):
        return JSONResponse(
            status_code=500,
            content={
                "error": "invalid_durable_history",
                "detail": "Stored preparation failed validation",
            },
        )

    @app.exception_handler(PreparationStorageError)
    async def preparation_storage_handler(_, exc):
        return JSONResponse(
            status_code=503,
            content={
                "error": "generation_preparation_unavailable",
                "detail": "Preparation storage is unavailable",
            },
        )

    @app.exception_handler(GenerationPreparationError)
    async def preparation_input_handler(_, exc):
        status = (
            409
            if exc.code.value in {"final_output_not_ready", "unsupported_source_version"}
            else 422
        )
        return JSONResponse(
            status_code=status,
            content={
                "error": exc.code.value,
                "detail": "Authoritative generation preparation failed validation",
            },
        )

    if settings.web_allowed_origins:
        app.add_middleware(
            CORSMiddleware,
            allow_origins=list(settings.web_allowed_origins),
            allow_credentials=False,
            allow_methods=["GET", "POST", "PATCH", "DELETE", "OPTIONS"],
            allow_headers=[
                "Authorization",
                "Content-Type",
                "X-Organization-ID",
                "Idempotency-Key",
                "If-Match",
            ],
        )
    api_logger = configure_json_logger("jewelai.api")
    app.add_middleware(RequestBodyLimitMiddleware, max_bytes=settings.http_max_request_bytes)
    app.add_middleware(
        RequestObservabilityMiddleware,
        logger=api_logger,
        service="api",
        environment=settings.environment,
        gcp_project_id=settings.gcp_project_id,
    )
    from .kb2_runtime import RetiredKnowledgeContract

    @app.exception_handler(RetiredKnowledgeContract)
    async def retired_knowledge_contract_handler(request, exc):
        return JSONResponse(
            status_code=410,
            content={
                "detail": {
                    "code": "retired_knowledge_contract",
                    "message": (
                        "This historical knowledge contract is retired. "
                        "Saved records are unchanged."
                    ),
                    "state_changed": False,
                }
            },
        )

    app.state.service = service
    app.state.prompt_enrichment_service = prompt_enrichment_service
    app.state.engine = engine
    app.state.llm_control = llm_control

    @app.exception_handler(NotFoundError)
    async def not_found_handler(_, exc):
        return _error_response(404, "not_found", str(exc))

    @app.exception_handler(AuthenticationError)
    async def authentication_handler(_, exc):
        return _error_response(
            401, "authentication_failed", str(exc), headers={"WWW-Authenticate": "Bearer"}
        )

    @app.exception_handler(AuthenticationUnavailableError)
    async def authentication_unavailable_handler(_, exc):
        return _error_response(503, "authentication_unavailable", str(exc))

    @app.exception_handler(AuthorizationDeniedError)
    async def authorization_handler(_, exc):
        return _error_response(403, "authorization_denied", str(exc))

    @app.exception_handler(MembershipNotFoundError)
    async def membership_not_found_handler(_, exc):
        return _error_response(404, "not_found", str(exc))

    @app.exception_handler(MembershipConflictError)
    async def membership_conflict_handler(_, exc):
        return _error_response(409, "membership_conflict", str(exc))

    @app.exception_handler(LastOwnerError)
    async def last_owner_handler(_, exc):
        return _error_response(409, "last_owner", str(exc))

    from jewelai_persistence import UnsupportedWorkflowVersionError

    @app.exception_handler(UnsupportedWorkflowVersionError)
    async def unsupported_workflow_version_handler(request, exc):
        return _error_response(
            409, "unsupported_workflow_version", "Explicit workflow3 is required"
        )

    @app.exception_handler(StaleRevisionError)
    async def stale_handler(_, exc):
        return _error_response(409, "stale_revision", str(exc))

    async def text_understanding_unavailable_handler(_, __):
        return _error_response(
            503,
            "text_understanding_unavailable",
            "Text understanding is temporarily unavailable",
        )

    app.add_exception_handler(TextUnderstandingTimeoutError, text_understanding_unavailable_handler)
    app.add_exception_handler(
        TextUnderstandingUnavailableError, text_understanding_unavailable_handler
    )

    @app.exception_handler(TextUnderstandingRejectedError)
    async def text_understanding_rejected_handler(_, __):
        return _error_response(
            422,
            "text_understanding_rejected",
            "The request could not be understood",
        )

    @app.exception_handler(TextUnderstandingInvalidResponseError)
    async def text_understanding_invalid_handler(_, __):
        return _error_response(
            502,
            "text_understanding_invalid_response",
            "Text understanding returned invalid data",
        )

    @app.exception_handler(GenerationStateConflictError)
    async def generation_state_handler(_, exc):
        return _error_response(409, "generation_state_conflict", str(exc))

    @app.exception_handler(SessionDeletionConflictError)
    async def session_deletion_conflict_handler(_, exc):
        return _error_response(409, "session_deletion_conflict", str(exc))

    @app.exception_handler(IterativeEditConflictError)
    async def iterative_edit_conflict_handler(_, exc):
        return _error_response(409, "iterative_edit_conflict", str(exc))

    @app.exception_handler(GenerationRetryNotAllowedError)
    async def generation_retry_handler(_, __):
        return _error_response(
            409,
            "generation_retry_not_allowed",
            "Generation run is not eligible for retry",
        )

    @app.exception_handler(AssetNotReadyError)
    async def asset_not_ready_handler(_, __):
        return _error_response(
            409,
            "asset_not_ready",
            "Asset is not ready for temporary read access",
        )

    async def asset_access_unavailable_handler(_, __):
        return _error_response(
            503,
            "asset_access_unavailable",
            "Temporary asset read access is unavailable",
        )

    app.add_exception_handler(AssetAccessUnavailableError, asset_access_unavailable_handler)
    app.add_exception_handler(AssetAccessContractError, asset_access_unavailable_handler)

    @app.exception_handler(UnsupportedAssetMediaTypeError)
    async def unsupported_asset_media_handler(_, __):
        return _error_response(
            415,
            "unsupported_asset_media_type",
            "Supported image types are PNG, JPEG, and WebP",
        )

    @app.exception_handler(AssetTooLargeError)
    async def asset_too_large_handler(_, __):
        return _error_response(
            413,
            "asset_too_large",
            "Uploaded Asset exceeds the configured size limit",
        )

    @app.exception_handler(InvalidAssetUploadError)
    async def invalid_asset_upload_handler(_, __):
        return _error_response(
            422,
            "invalid_asset_content",
            "Uploaded content is not a valid supported image",
        )

    @app.exception_handler(AssetUploadUnavailableError)
    async def asset_upload_unavailable_handler(_, __):
        return _error_response(
            503,
            "asset_upload_unavailable",
            "Private Asset storage is temporarily unavailable",
        )

    @app.exception_handler(UnknownGenerationProfileError)
    async def generation_profile_handler(_, exc):
        return _error_response(422, "unknown_generation_profile", str(exc))

    @app.exception_handler(NoVisualizationProfilesError)
    async def visualization_profile_handler(_, exc):
        return _error_response(422, "no_visualization_profiles", str(exc))

    @app.exception_handler(VisualizationSelectionConflictError)
    async def visualization_selection_handler(_, exc):
        return _error_response(409, "visualization_selection_conflict", str(exc))

    @app.exception_handler(ReferenceBindingConflictError)
    async def reference_binding_conflict_handler(_, exc):
        return _error_response(409, "reference_binding_conflict", str(exc))

    @app.exception_handler(ReferenceBindingIntegrityError)
    async def reference_binding_integrity_handler(_, exc):
        return _error_response(422, "reference_binding_invalid", str(exc))

    @app.exception_handler(VisualizationVerificationConflictError)
    async def verification_conflict_handler(_, exc):
        return _error_response(409, "visualization_verification_conflict", str(exc))

    @app.exception_handler(VisualizationVerificationIntegrityError)
    async def verification_integrity_handler(_, exc):
        return _error_response(422, "visualization_verification_invalid", str(exc))

    @app.exception_handler(LockedFieldConflictError)
    async def locked_handler(_, exc):
        return _error_response(409, "locked_field_conflict", str(exc))

    @app.exception_handler(SpecificationNotReadyError)
    async def not_ready_handler(_, exc):
        from fastapi.responses import JSONResponse

        decision = exc.decision
        return JSONResponse(
            status_code=409,
            content={
                "error": "specification_not_ready",
                "detail": str(exc),
                "decision": decision.decision,
                "reason_code": decision.reason_code,
                "target": decision.target,
                "concrete_target": decision.concrete_target,
            },
        )

    async def invalid_handler(_, exc):
        return _error_response(422, "invalid_transition", str(exc))

    app.add_exception_handler(InvalidTransitionError, invalid_handler)
    app.add_exception_handler(ValidationError, invalid_handler)
    app.add_exception_handler(ValueError, invalid_handler)

    from jewelai_domain.roles import RoleCatalogUnavailableError

    @app.exception_handler(RoleCatalogUnavailableError)
    async def role_catalog_handler(_, exc):
        return _error_response(
            503, "role_catalog_unavailable", "Current role catalog is unavailable"
        )

    @app.exception_handler(UnknownRoleError)
    async def role_handler(_, exc):
        return _error_response(422, "invalid_role", str(exc))

    @app.exception_handler(UnsupportedLocaleError)
    async def locale_handler(_, exc):
        return _error_response(422, "unsupported_locale", str(exc))

    @app.exception_handler(ArtifactConfigurationError)
    async def artifact_handler(_, exc):
        return _error_response(500, "invalid_artifact_configuration", str(exc))

    @app.exception_handler(PromptEnrichmentRuntimeError)
    async def prompt_enrichment_handler(_, exc):
        status, code = _prompt_enrichment_error(exc.code)
        return _error_response(status, code, str(exc))

    @app.exception_handler(ContinuationReadError)
    async def continuation_read_handler(_, exc):
        return _error_response(exc.status, exc.code, str(exc))

    @app.get("/health")
    def health():
        return {"status": "ok"}

    bearer = HTTPBearer(auto_error=False)

    def get_authenticated_principal(
        request: Request,
        credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer)],
    ) -> AuthenticatedPrincipal:
        if credentials is None or credentials.scheme.lower() != "bearer":
            raise AuthenticationError("Bearer authentication is required")
        identity = token_verifier.verify(credentials.credentials)
        return request.app.state.service.resolve_identity(identity)

    Authenticated = Annotated[AuthenticatedPrincipal, Depends(get_authenticated_principal)]

    from jewelai_persistence.llm_control import ControlConflict, ControlUnavailable
    from pydantic import BaseModel, ConfigDict, Field
    from sqlalchemy.exc import SQLAlchemyError

    class ActivateLlmRequest(BaseModel):
        model_config = ConfigDict(extra="forbid")
        profile_id: str = Field(min_length=1, max_length=64, pattern=r"^[a-z][a-z0-9_-]*$")
        expected_revision: UUID

    def platform_operator(principal: Authenticated):
        if principal.principal_id not in settings.platform_operator_ids:
            raise AuthorizationDeniedError("Platform operator permission required")
        return principal

    PlatformOperator = Annotated[AuthenticatedPrincipal, Depends(platform_operator)]

    def knowledge_diagnostics():
        knowledge = getattr(prompt_enrichment_service, "first_turn_knowledge", None)
        if knowledge is None:
            return {
                "status": "unconfigured",
                "configured_release_id": settings.first_turn_knowledge_release_id,
            }
        try:
            return knowledge.diagnostics()
        except SQLAlchemyError:
            return {
                "status": "unverified",
                "failure_code": "knowledge_storage_unavailable",
                "configured_release_id": settings.first_turn_knowledge_release_id,
            }

    @app.get("/v1/admin/runtime")
    def get_admin_runtime(operator: PlatformOperator, response: Response):
        response.headers["Cache-Control"] = "no-store, private"
        from .conversation_profiles import describe_registry

        fixed_qwen_transport = "not_configured"
        if llm_control:
            if llm_control.fixed:
                try:
                    llm_control.fixed.verify_transport()
                    response.headers["X-JewelAI-Fixed-Transport"] = llm_control.fixed.binding_hash
                    fixed_qwen_transport = "verified"
                except ControlUnavailable:
                    response.headers["X-JewelAI-Fixed-Transport"] = "unverified"
                    fixed_qwen_transport = "unverified"
            try:
                llm = llm_control.snapshot()
            except (ControlUnavailable, SQLAlchemyError):
                llm = {"verification": "control_storage_unavailable", "serving_profile": None}
        else:
            config = settings.conversation
            llm = describe_registry(settings.llm_registry_json, "disabled")
            llm.update(
                selected_profile=config.profile_id if config else "disabled",
                selected_provider=config.provider if config else None,
                selected_model=config.model if config else None,
                verification="startup_configuration_only",
                serving_profile=None,
            )
        return {
            "llm": llm,
            "knowledge": knowledge_diagnostics(),
            "persistence_backend": engine.dialect.name,
            "control_mode": "shared" if llm_control else "startup",
            "fixed_qwen_transport": fixed_qwen_transport,
        }

    @app.get("/v1/admin/llm")
    def get_admin_llm(principal: Authenticated, response: Response):
        if principal.principal_id != settings.preprod_authority_observer_id:
            platform_operator(principal)
        response.headers["Cache-Control"] = "no-store, private"
        if llm_control is None:
            raise HTTPException(503, "LLM control is disabled")
        try:
            return {**llm_control.snapshot(), "knowledge": knowledge_diagnostics()}
        except (ControlUnavailable, SQLAlchemyError):
            raise HTTPException(503, "LLM control storage unavailable") from None

    @app.post("/v1/admin/llm/activate")
    def activate_admin_llm(
        request: ActivateLlmRequest, operator: PlatformOperator, response: Response
    ):
        response.headers["Cache-Control"] = "no-store, private"
        if llm_control is None:
            raise HTTPException(503, "LLM control is disabled")
        try:
            snapshot = llm_control.activate(
                request.profile_id, str(request.expected_revision), operator.principal_id
            )
        except ControlConflict:
            raise HTTPException(409, "Stale revision or conflicting transition") from None
        except ValueError:
            raise HTTPException(422, "Profile is invalid, unapproved or inaccessible") from None
        except (ControlUnavailable, SQLAlchemyError):
            raise HTTPException(503, "LLM control unavailable") from None
        if snapshot["switching"]:
            response.status_code = 202
        return {**snapshot, "knowledge": knowledge_diagnostics()}

    def require_header_organization(
        request: Request,
        principal: Authenticated,
        organization_id: Annotated[UUID, Header(alias="X-Organization-ID")],
    ) -> UUID:
        service.require_organization_member(organization_id, principal.principal_id)
        raw_sid = request.path_params.get("session_id")
        if raw_sid is not None:
            try:
                sid = UUID(str(raw_sid))
            except ValueError as exc:
                raise HTTPException(422, "Invalid session identifier") from exc
            # Every public session route, including native enrichment and signed
            # Asset access, must reject retired sessions. DELETE remains idempotent.
            if not (
                request.method == "DELETE"
                and getattr(request.scope.get("route"), "path", "") == "/sessions/{session_id}"
            ):
                service.repository.get_design_session(sid, organization_id)
        return organization_id

    AuthorizedOrganization = Annotated[UUID, Depends(require_header_organization)]

    async def validate_f04_request_body(request: Request, organization_id: AuthorizedOrganization):
        # Authorization remains ahead of new wire validation and duplicate handling.
        await _strict_f04_request_body(request)

    @app.get("/me", response_model=MeResponse)
    def get_me(principal: Authenticated):
        return service.get_me(principal)

    @app.get("/roles")
    def list_roles(_: Authenticated):
        return tuple(service.artifacts.roles.get_profile(r) for r in service.artifacts.roles)

    @app.get("/roles/{role_id}")
    def get_role(role_id: str, _: Authenticated):
        return service.artifacts.roles.get_profile(role_id)

    @app.get("/roles/{role_id}/context")
    def get_role_context(role_id: str, _: Authenticated):
        profile = service.artifacts.roles.get_profile(role_id)
        return {
            "role_id": profile.role_id,
            "revision": profile.revision,
            "registry": profile.role_data["registry_entry"],
            "passport": profile.role_data.get("passport"),
            "conversation_policy": None,
            "authorization_effect": "none",
        }

    # Knowledge Library 2.0 read-only HTTP surface (ADR 0048); disabled unless configured.
    from .knowledge_routes import KnowledgeHttpConfig, register_knowledge_routes

    knowledge_config = knowledge_http or KnowledgeHttpConfig.from_environment()
    if knowledge_config.enabled:
        from .knowledge_routes import existing_consumer_principal

        def knowledge_principal(
            credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer)],
        ):
            if credentials is None or credentials.scheme.lower() != "bearer":
                raise AuthenticationError("Bearer authentication is required")
            identity = token_verifier.verify(credentials.credentials)
            return existing_consumer_principal(factory, identity)

        KnowledgeAuthenticated = Annotated[AuthenticatedPrincipal, Depends(knowledge_principal)]
        register_knowledge_routes(app, KnowledgeAuthenticated, factory, knowledge_config)

    @app.get("/ui/catalog", response_model=UiCatalogResponse)
    def get_ui_catalog(_: Authenticated):
        return service.get_ui_catalog()

    @app.post("/organizations", response_model=OrganizationResponse, status_code=201)
    def create_organization(request: CreateOrganizationRequest, principal: Authenticated):
        return service.create_organization(request.name, principal.principal_id)

    @app.post(
        "/sessions/{session_id}/generation-preparations",
        dependencies=[Depends(validate_f04_request_body)],
        response_model=GenerationPreparationSummary | GenerationPreparationSummaryV2,
    )
    def create_generation_preparation(
        session_id: UUID,
        request: GenerationPreparationRequest | GenerationPreparationRequestV2,
        principal: Authenticated,
        organization_id: AuthorizedOrganization,
        response: Response,
        idempotency_key: Annotated[UUID, Header(alias="Idempotency-Key")],
    ):
        if prompt_enrichment_service is None:
            return JSONResponse(
                status_code=503,
                content={
                    "error": "generation_preparation_unavailable",
                    "detail": "Authoritative enrichment runtime is unavailable",
                },
            )
        result, replayed = preparation_service.create(
            session_id, organization_id, principal.principal_id, idempotency_key, request
        )
        response.status_code = 200 if replayed else 201
        return result

    @app.get(
        "/sessions/{session_id}/generation-preparations/{preparation_id}",
        response_model=GenerationPreparationSummary | GenerationPreparationSummaryV2,
    )
    def get_generation_preparation(
        session_id: UUID,
        preparation_id: UUID,
        principal: Authenticated,
        organization_id: AuthorizedOrganization,
    ):
        return preparation_service.get(
            session_id, organization_id, principal.principal_id, preparation_id
        )

    @app.get("/organizations/{organization_id}/memberships", response_model=MembershipListResponse)
    def list_memberships(organization_id: UUID, principal: Authenticated):
        return service.list_memberships(organization_id, principal.principal_id)

    @app.post(
        "/organizations/{organization_id}/memberships",
        response_model=MembershipResponse,
        status_code=201,
    )
    def add_membership(
        organization_id: UUID, request: CreateMembershipRequest, principal: Authenticated
    ):
        return service.add_membership(
            organization_id, principal.principal_id, request.principal_id, request.role
        )

    @app.patch(
        "/organizations/{organization_id}/memberships/{principal_id}",
        response_model=MembershipResponse,
    )
    def update_membership(
        organization_id: UUID,
        principal_id: UUID,
        request: UpdateMembershipRequest,
        principal: Authenticated,
    ):
        return service.update_membership(
            organization_id, principal.principal_id, principal_id, request.role
        )

    @app.delete("/organizations/{organization_id}/memberships/{principal_id}", status_code=204)
    def delete_membership(
        organization_id: UUID, principal_id: UUID, principal: Authenticated
    ) -> Response:
        service.delete_membership(organization_id, principal.principal_id, principal_id)
        return Response(status_code=204)

    @app.post(
        "/organizations/{organization_id}/projects",
        response_model=ProjectResponse,
        status_code=201,
    )
    def create_project(
        organization_id: UUID, request: CreateProjectRequest, principal: Authenticated
    ):
        service.require_organization_member(organization_id, principal.principal_id)
        return service.create_project(organization_id, request.name)

    @app.get("/organizations/{organization_id}/projects", response_model=ProjectListResponse)
    def list_projects(organization_id: UUID, principal: Authenticated):
        service.require_organization_member(organization_id, principal.principal_id)
        return service.list_projects(organization_id)

    @app.post("/projects/{project_id}/sessions", response_model=SessionResponse, status_code=201)
    def create_session(
        project_id: UUID,
        request: CreateSessionRequest,
        organization_id: AuthorizedOrganization,
    ):
        return service.create_session(project_id, organization_id, request)

    @app.get("/projects/{project_id}/sessions", response_model=SessionListResponse)
    def list_sessions(project_id: UUID, organization_id: AuthorizedOrganization):
        return service.list_sessions(project_id, organization_id)

    @app.get("/sessions/{session_id}", response_model=SessionResponse)
    def get_session(
        session_id: UUID,
        organization_id: AuthorizedOrganization,
    ):
        return service.get_session(session_id, organization_id)

    @app.delete("/sessions/{session_id}", status_code=204, response_class=Response)
    def delete_session(
        session_id: UUID, principal: Authenticated, organization_id: AuthorizedOrganization
    ):
        service.repository.retire_design_session(
            session_id, organization_id, principal.principal_id, service._clock()
        )
        return Response(status_code=204)

    @app.get(
        "/sessions/{session_id}/schema-v1-1-eligibility",
        response_model=SchemaV1_1MigrationEligibility,
    )
    def get_schema_v1_1_migration_eligibility(
        session_id: UUID,
        organization_id: AuthorizedOrganization,
    ):
        return service.get_schema_v1_1_migration_eligibility(session_id, organization_id)

    @app.post(
        "/sessions/{session_id}/schema-v1-1-upgrade",
        response_model=DesignRevisionV1_1,
    )
    def upgrade_session_schema_v1_1(
        session_id: UUID,
        request: UpgradeSchemaV1_1Request,
        organization_id: AuthorizedOrganization,
    ):
        return service.upgrade_session_schema_v1_1(session_id, organization_id, request)

    @app.post("/sessions/{session_id}/transcriptions")
    async def transcribe_session_audio(
        session_id: UUID,
        organization_id: AuthorizedOrganization,
        request: Request,
        audio: Annotated[UploadFile, File()],
        language: str | None = None,
    ):
        """Return editable speech text without modifying a session or persisting audio."""
        import math
        import re
        import time

        import requests
        from google.auth.transport.requests import Request as GoogleAuthRequest
        from google.oauth2.id_token import fetch_id_token

        started = time.perf_counter()
        timings = {
            "event": "speech_transcription",
            "request_id": request.state.request_id,
            "audio_read_ms": None,
            "auth_ms": None,
            "upstream_ms": None,
            "processing_ms": None,
            "upstream_status": None,
            "outcome": "rejected",
        }
        # AuthorizedOrganization validates tenant membership and the active session.
        try:
            service_url = os.getenv("STT_SERVICE_URL", "")
            if not re.fullmatch(r"https://[a-z0-9-]+(?:\.[a-z0-9-]+)*\.run\.app", service_url):
                return _error_response(503, "stt_unavailable", "Speech service unavailable")
            content_type = (audio.content_type or "").split(";", 1)[0].strip().lower()
            if content_type not in {"audio/wav", "audio/webm", "audio/ogg"}:
                return _error_response(415, "unsupported_audio", "Unsupported speech format")
            if language not in (None, "ru", "en"):
                return _error_response(422, "unsupported_language", "Unsupported language")
            reading = time.perf_counter()
            content = await audio.read(10 * 1024 * 1024 + 1)
            timings["audio_read_ms"] = round((time.perf_counter() - reading) * 1000, 3)
            if not content or len(content) > 10 * 1024 * 1024:
                return _error_response(413, "audio_too_large", "Speech recording exceeds limits")

            # Only the server receives Google service identity; no external inference API.
            def call_stt():
                authorizing = time.perf_counter()
                token = fetch_id_token(GoogleAuthRequest(), service_url)
                timings["auth_ms"] = round((time.perf_counter() - authorizing) * 1000, 3)
                upstream = time.perf_counter()
                with requests.post(
                    service_url + "/internal/v1/transcriptions",
                    params={"language": language} if language else None,
                    data=content,
                    headers={"Authorization": "Bearer " + token, "Content-Type": content_type},
                    timeout=55,
                    allow_redirects=False,
                    stream=True,
                ) as response:
                    timings["upstream_status"] = response.status_code
                    if response.status_code != 200:
                        raise ValueError("stt_response_unavailable")
                    body = bytearray()
                    for chunk in response.iter_content(chunk_size=8192):
                        if len(body) + len(chunk) > 65536:
                            raise ValueError("stt_response_unavailable")
                        body.extend(chunk)
                    payload = json.loads(body)
                timings["upstream_ms"] = round((time.perf_counter() - upstream) * 1000, 3)
                if (
                    not isinstance(payload, dict)
                    or payload.get("schema_version") != "1.0.0"
                    or payload.get("status") not in {"transcribed", "silence"}
                    or not isinstance(payload.get("text"), str)
                    or len(payload["text"]) > 8192
                ):
                    raise ValueError("invalid_stt_response")
                processing = payload.get("processing_ms")
                if (
                    type(processing) in (int, float)
                    and math.isfinite(processing)
                    and 0 <= processing <= 60000
                ):
                    timings["processing_ms"] = processing
                timings["outcome"] = payload["status"]
                return {key: payload[key] for key in ("schema_version", "status", "text")}

            try:
                return await asyncio.to_thread(call_stt)
            except requests.Timeout:
                timings["outcome"] = "timeout"
                return _error_response(504, "stt_timeout", "Speech service timed out")
            except Exception:
                timings["outcome"] = "unavailable"
                # Upstream text, credentials and internal error details are never returned.
                return _error_response(503, "stt_unavailable", "Speech service unavailable")
        finally:
            await audio.close()
            timings["total_ms"] = round((time.perf_counter() - started) * 1000, 3)
            api_logger.info("Speech transcription completed", extra={"jewelai_fields": timings})

    @app.post("/sessions/{session_id}/messages", response_model=MessageResponse, status_code=201)
    def create_message(
        session_id: UUID,
        request: CreateMessageRequest,
        organization_id: AuthorizedOrganization,
    ):
        return service.create_message(session_id, organization_id, request.content)

    @app.post("/sessions/{session_id}/parser-proposals", response_model=AnyParserProposal)
    def create_parser_proposal(
        session_id: UUID,
        request: ParserProposalRequest,
        organization_id: AuthorizedOrganization,
    ):
        return service.create_parser_proposal(session_id, organization_id, request)

    @app.post(
        "/sessions/{session_id}/text-intake",
        response_model=TextIntakeResponse,
        status_code=201,
    )
    def create_text_intake(
        session_id: UUID,
        request: TextIntakeRequest,
        organization_id: AuthorizedOrganization,
    ):
        return service.create_text_intake(session_id, organization_id, request)

    @app.post(
        "/sessions/{session_id}/iterative-edits",
        response_model=IterativeEditResponse,
        status_code=201,
    )
    def create_iterative_edit(
        session_id: UUID,
        request: IterativeEditRequest,
        organization_id: AuthorizedOrganization,
    ):
        return service.create_iterative_edit(session_id, organization_id, request)

    @app.post(
        "/sessions/{session_id}/iterative-edits/{edit_id}/messages",
        response_model=IterativeEditResponse,
    )
    def continue_iterative_edit(
        session_id: UUID,
        edit_id: UUID,
        request: IterativeEditRequest,
        organization_id: AuthorizedOrganization,
    ):
        return service.continue_iterative_edit(session_id, edit_id, organization_id, request)

    @app.get("/sessions/{session_id}/revisions", response_model=RevisionListResponse)
    def list_revisions(
        session_id: UUID,
        organization_id: AuthorizedOrganization,
    ):
        return RevisionListResponse(
            revisions=repository.list_revisions(session_id, organization_id)
        )

    @app.get("/sessions/{session_id}/revisions/{revision_id}")
    def get_revision(
        session_id: UUID,
        revision_id: UUID,
        organization_id: AuthorizedOrganization,
    ):
        return repository.get_revision(session_id, revision_id, organization_id)

    @app.post(
        "/sessions/{session_id}/prompt-revisions",
        response_model=PromptRevisionResponse,
        status_code=201,
    )
    def create_prompt_revision(
        session_id: UUID,
        request: CreatePromptRevisionRequest,
        organization_id: AuthorizedOrganization,
    ):
        return service.create_prompt_revision(session_id, organization_id, request)

    @app.get(
        "/sessions/{session_id}/prompt-revisions",
        response_model=PromptRevisionListResponse,
    )
    def list_prompt_revisions(
        session_id: UUID,
        organization_id: AuthorizedOrganization,
    ):
        return service.list_prompt_revisions(session_id, organization_id)

    @app.get(
        "/sessions/{session_id}/prompt-revisions/{prompt_revision_id}",
        response_model=PromptRevisionResponse,
    )
    def get_prompt_revision(
        session_id: UUID,
        prompt_revision_id: UUID,
        organization_id: AuthorizedOrganization,
    ):
        return service.get_prompt_revision(session_id, prompt_revision_id, organization_id)

    @app.post(
        "/sessions/{session_id}/generation-runs", response_model=GenerationRun, status_code=201
    )
    def create_generation_run(
        session_id: UUID,
        request: CreateGenerationRunRequest,
        organization_id: AuthorizedOrganization,
    ):
        return service.create_generation_run(session_id, organization_id, request)

    @app.post(
        "/sessions/{session_id}/generation-runs/{generation_run_id}/retry",
        response_model=GenerationRun,
        status_code=201,
    )
    def retry_generation_run(
        session_id: UUID,
        generation_run_id: UUID,
        request: RetryGenerationRunRequest,
        response: Response,
        organization_id: AuthorizedOrganization,
    ):
        run, created = service.retry_generation_run(
            session_id, generation_run_id, organization_id, request
        )
        if not created:
            response.status_code = 200
        return run

    @app.get("/sessions/{session_id}/generation-runs", response_model=GenerationRunListResponse)
    def list_generation_runs(
        session_id: UUID,
        organization_id: AuthorizedOrganization,
    ):
        return service.list_generation_runs(session_id, organization_id)

    @app.get(
        "/sessions/{session_id}/generation-runs/{generation_run_id}",
        response_model=GenerationRun,
    )
    def get_generation_run(
        session_id: UUID,
        generation_run_id: UUID,
        organization_id: AuthorizedOrganization,
    ):
        return service.get_generation_run(session_id, generation_run_id, organization_id)

    @app.post(
        "/sessions/{session_id}/visualization-iterations",
        response_model=VisualizationIterationResponse,
        status_code=201,
    )
    def create_visualization_iteration(
        session_id: UUID,
        request: CreateVisualizationIterationRequest,
        organization_id: AuthorizedOrganization,
    ):
        return service.create_visualization_iteration(session_id, organization_id, request)

    @app.get(
        "/sessions/{session_id}/visualization-iterations",
        response_model=VisualizationIterationListResponse,
    )
    def list_visualization_iterations(session_id: UUID, organization_id: AuthorizedOrganization):
        return service.list_visualization_iterations(session_id, organization_id)

    @app.get(
        "/sessions/{session_id}/visualization-iterations/{iteration_id}",
        response_model=VisualizationIterationResponse,
    )
    def get_visualization_iteration(
        session_id: UUID,
        iteration_id: UUID,
        organization_id: AuthorizedOrganization,
    ):
        return service.get_visualization_iteration(session_id, iteration_id, organization_id)

    @app.post(
        "/sessions/{session_id}/visualization-iterations/{iteration_id}/decision",
        response_model=VisualizationIterationResponse,
    )
    def decide_visualization_iteration(
        session_id: UUID,
        iteration_id: UUID,
        request: VisualizationDecisionRequest,
        organization_id: AuthorizedOrganization,
        principal: Authenticated,
    ):
        return service.decide_visualization_iteration(
            session_id,
            iteration_id,
            organization_id,
            principal.principal_id,
            request,
        )

    @app.post(
        "/sessions/{session_id}/reference-bindings",
        response_model=ReferenceBinding,
        status_code=201,
    )
    def create_reference_binding(
        session_id: UUID,
        binding: ReferenceBinding,
        organization_id: AuthorizedOrganization,
    ):
        return service.create_reference_binding(session_id, organization_id, binding)

    @app.get(
        "/sessions/{session_id}/reference-bindings",
        response_model=ReferenceBindingListResponse,
    )
    def list_reference_bindings(
        session_id: UUID,
        organization_id: AuthorizedOrganization,
    ):
        return service.list_reference_bindings(session_id, organization_id)

    @app.get(
        "/sessions/{session_id}/reference-bindings/{binding_id}",
        response_model=ReferenceBinding,
    )
    def get_reference_binding(
        session_id: UUID,
        binding_id: str,
        organization_id: AuthorizedOrganization,
    ):
        return service.get_reference_binding(session_id, binding_id, organization_id)

    @app.post(
        "/sessions/{session_id}/visualization-verifications",
        response_model=VisualizationVerificationResult,
        status_code=201,
    )
    def create_visualization_verification(
        session_id: UUID,
        result: VisualizationVerificationResult,
        organization_id: AuthorizedOrganization,
    ):
        return service.create_visualization_verification(session_id, organization_id, result)

    @app.get(
        "/sessions/{session_id}/visualization-verifications",
        response_model=VisualizationVerificationListResponse,
    )
    def list_visualization_verifications(
        session_id: UUID,
        organization_id: AuthorizedOrganization,
    ):
        return service.list_visualization_verifications(session_id, organization_id)

    @app.get(
        "/sessions/{session_id}/visualization-verifications/{verification_id}",
        response_model=VisualizationVerificationResult,
    )
    def get_visualization_verification(
        session_id: UUID,
        verification_id: str,
        organization_id: AuthorizedOrganization,
    ):
        return service.get_visualization_verification(session_id, verification_id, organization_id)

    @app.get("/sessions/{session_id}/assets", response_model=AssetListResponse)
    def list_assets(
        session_id: UUID,
        organization_id: AuthorizedOrganization,
    ):
        return service.list_assets(session_id, organization_id)

    @app.get(
        "/sessions/{session_id}/dictionary-options",
        response_model=DictionaryOptionsResponse,
    )
    def get_dictionary_options(session_id: UUID, organization_id: AuthorizedOrganization):
        return service.get_dictionary_options(session_id, organization_id)

    @app.post(
        "/sessions/{session_id}/assets",
        response_model=AssetResponse,
        status_code=201,
    )
    async def create_reference_asset(
        session_id: UUID,
        request: Request,
        organization_id: AuthorizedOrganization,
        file: Annotated[UploadFile, File()],
    ):
        # Resolve tenant/session scope before inspecting untrusted upload details.
        service.get_session(session_id, organization_id)
        form = await request.form()
        if len(form.getlist("file")) != 1:
            raise InvalidAssetUploadError("Exactly one Asset file is required")
        declared_content_type = _asset_content_type(file.content_type)
        content = await _read_bounded_upload(file, settings.asset_upload_max_bytes)
        return service.create_reference_asset(
            session_id,
            organization_id,
            declared_content_type,
            content,
        )

    @app.get("/sessions/{session_id}/assets/{asset_id}", response_model=AssetResponse)
    def get_asset(
        session_id: UUID,
        asset_id: UUID,
        organization_id: AuthorizedOrganization,
    ):
        return service.get_asset(session_id, asset_id, organization_id)

    @app.post(
        "/sessions/{session_id}/assets/{asset_id}/access",
        response_model=SignedAssetReadAccess,
    )
    def create_asset_access(
        session_id: UUID,
        asset_id: UUID,
        request: CreateAssetAccessRequest,
        response: Response,
        organization_id: AuthorizedOrganization,
    ):
        access = service.create_asset_read_access(
            session_id,
            asset_id,
            organization_id,
            request.ttl_seconds,
        )
        response.headers["Cache-Control"] = "no-store, private"
        response.headers["Pragma"] = "no-cache"
        return access

    @app.post("/sessions/{session_id}/revisions")
    def transition_revision(
        session_id: UUID,
        request: RevisionTransitionRequest,
        organization_id: AuthorizedOrganization,
    ):
        return service.transition_revision(session_id, organization_id, request)

    @app.post("/sessions/{session_id}/evaluate", response_model=EvaluationResponse)
    def evaluate(
        session_id: UUID,
        request: EvaluateRequest,
        organization_id: AuthorizedOrganization,
    ):
        return service.evaluate(session_id, organization_id, request)

    if completion_registry is not None or settings.completion_policy_path is not None:
        from .completion import (
            CompleteRequest,
            CompletionContext,
            CompletionResponse,
            CompletionService,
            load_registry,
        )

        if prompt_enrichment_service is None:
            raise ValueError("Completion requires qualified Prompt Enrichment")
        completion = CompletionService(
            prompt_enrichment_service,
            completion_registry
            if completion_registry is not None
            else load_registry(settings.completion_policy_path, settings.completion_policy_sha256),
            clock=clock,
        )
        app.state.completion_service = completion
        prompt_enrichment_service.kb2_completion_registry = completion.registry

        @app.post(
            "/v1/sessions/{session_id}/prompt-enrichment/completions",
            dependencies=[Depends(validate_f04_request_body)],
            response_model=CompletionResponse | Kb2CommandResponse,
        )
        def complete_design(
            session_id: UUID,
            request: CompleteRequest | Kb2Complete | Kb2InlineComplete,
            organization_id: AuthorizedOrganization,
            principal: Authenticated,
            response: Response,
        ):
            response.headers["Cache-Control"] = "no-store, private"
            if isinstance(request, Kb2Complete):
                return native_call(
                    kb2_native.execute,
                    prompt_enrichment_service,
                    session_id,
                    organization_id,
                    request,
                    principal.principal_id,
                    kind="COMPLETE",
                )
            return completion.execute(session_id, organization_id, principal.principal_id, request)

        @app.get(
            "/v1/sessions/{session_id}/prompt-enrichment/completions/current",
            response_model=CompletionResponse | CompletionContext | Kb2CompletionRead,
        )
        def current_completion(
            session_id: UUID,
            organization_id: AuthorizedOrganization,
            principal: Authenticated,
            response: Response,
        ):
            response.headers["Cache-Control"] = "no-store, private"
            if kb2_native.eligible(
                prompt_enrichment_service.repository, session_id, organization_id
            ):
                return native_call(
                    kb2_native.completion_current,
                    prompt_enrichment_service,
                    session_id,
                    organization_id,
                )
            return completion.current(session_id, organization_id, principal.principal_id)

    if prompt_enrichment_service is not None:
        from .conversation import ConversationResponse, read_conversation
        from .first_turn import FirstTurnMessageRequest, FirstTurnRead, FirstTurnRequest
        from .first_turn import save_message as save_first_turn_message
        from .natural_turn import NaturalTurnRead, NaturalTurnRequest
        from .natural_turn import execute as execute_natural_turn
        from .natural_turn import input_options as natural_turn_options
        from .natural_turn import read as read_natural_turn

        def checked_natural_call(function, *args):
            try:
                return function(*args)
            except (EnrichmentIntegrityError, KeyError, TypeError) as exc:
                raise PromptEnrichmentRuntimeError(
                    PromptEnrichmentRuntimeErrorCode.INVALID_HISTORY,
                    "US-01 durable source or delivery failed verification",
                ) from exc

        from . import kb2_continuation as kb2_native
        from .clarification_policy import Candidate
        from .clarification_round import ClarificationRounds, RoundRequest, RoundResponse

        rounds = (
            ClarificationRounds(prompt_enrichment_service, Candidate.load(settings.repository_root))
            if settings.st02_clarification_enabled
            else None
        )
        app.state.clarification_rounds = rounds
        prompt_enrichment_service.kb2_rounds_enabled = rounds is not None
        prompt_enrichment_service.kb2_rounds_cutoff = (
            settings.st02_clarification_sessions_created_from
        )
        prompt_enrichment_service.kb2_candidate = Candidate.load(settings.repository_root)

        def native_call(function, *args, **kwargs):
            try:
                return function(*args, **kwargs)
            except (EnrichmentIntegrityError, KeyError, TypeError, ValueError) as exc:
                if isinstance(exc, ContinuationReadError):
                    raise
                raise ContinuationReadError(
                    500, "invalid_durable_history", "KB2 source/history verification failed"
                ) from exc

        def require_rounds(session_id, organization_id):
            if rounds is None:
                raise HTTPException(503, "ST-02 candidate is not enabled")
            cutoff = settings.st02_clarification_sessions_created_from
            if cutoff is not None:
                created = service.get_session(session_id, organization_id).created_at
                # PostgreSQL retains timezone; SQLite stores the same UTC clock naively.
                created = created.replace(tzinfo=UTC) if created.tzinfo is None else created
                if created < cutoff:
                    raise HTTPException(404, "Session not found")
            return rounds

        def checked_round_call(function, *args):
            try:
                return function(*args)
            except (EnrichmentIntegrityError, KeyError, TypeError, ValueError) as exc:
                raise PromptEnrichmentRuntimeError(
                    PromptEnrichmentRuntimeErrorCode.INVALID_HISTORY,
                    "ST-02 durable source or delivery failed verification",
                ) from exc

        @app.get(
            "/v1/sessions/{session_id}/prompt-enrichment/clarification-round",
            response_model=RoundResponse,
            response_model_exclude_unset=True,
        )
        def read_clarification_round(
            session_id: UUID, organization_id: AuthorizedOrganization, response: Response
        ):
            response.headers["Cache-Control"] = "no-store, private"
            current = require_rounds(session_id, organization_id)
            if (
                native_call(
                    kb2_native.frozen_rounds, prompt_enrichment_service, session_id, organization_id
                )
                is not None
            ):
                raise ContinuationReadError(
                    409,
                    "kb2_native_handoff",
                    "Read workflow_version=4.0.0 for current KB2 continuation",
                )
            return checked_round_call(current.get, session_id, organization_id)

        @app.post(
            "/v1/sessions/{session_id}/prompt-enrichment/clarification-round",
            response_model=RoundResponse,
            response_model_exclude_unset=True,
        )
        def submit_clarification_round(
            session_id: UUID,
            request: RoundRequest,
            organization_id: AuthorizedOrganization,
            response: Response,
        ):
            response.headers["Cache-Control"] = "no-store, private"
            current = require_rounds(session_id, organization_id)
            frozen = native_call(
                kb2_native.frozen_rounds, prompt_enrichment_service, session_id, organization_id
            )
            retained = checked_round_call(
                (frozen or current).replay, session_id, organization_id, request
            )
            if frozen is not None and retained is None:
                raise ContinuationReadError(
                    409,
                    "kb2_native_handoff",
                    "Use the current workflow_version=4.0.0 clarification capability",
                )
            if retained is not None:
                return retained  # Retained delivered replay requires no model admission.
            try:
                if llm_control:
                    result, created = checked_round_call(
                        llm_control.run_clarification, current, session_id, organization_id, request
                    )
                else:
                    if conversation_model is not None:
                        from .llm_admin import guard_clarification_startup_model

                        guard_clarification_startup_model(factory, settings.environment)
                    result, created = checked_round_call(
                        current.post, session_id, organization_id, request, conversation_model
                    )
            except (ControlUnavailable, SQLAlchemyError):
                raise HTTPException(
                    503, "Clarification inference or storage is unavailable"
                ) from None
            response.status_code = (
                202 if result["delivery_status"] == "pending" else 201 if created else 200
            )
            return result

        @app.get("/v1/sessions/{session_id}/prompt-enrichment/first-turn/options")
        def get_first_turn_options(
            session_id: UUID, organization_id: AuthorizedOrganization, response: Response
        ):
            response.headers["Cache-Control"] = "no-store, private"
            return natural_turn_options(
                prompt_enrichment_service,
                session_id,
                organization_id,
                model_configured=llm_control.configured()
                if llm_control
                else conversation_model is not None,
            )

        @app.post(
            "/v1/sessions/{session_id}/prompt-enrichment/first-turn/messages",
            response_model=MessageResponse,
            status_code=201,
        )
        def create_first_turn_message(
            session_id: UUID,
            request: FirstTurnMessageRequest,
            organization_id: AuthorizedOrganization,
            response: Response,
        ):
            response.headers["Cache-Control"] = "no-store, private"
            return save_first_turn_message(
                prompt_enrichment_service, session_id, organization_id, request
            )

        @app.post(
            "/v1/sessions/{session_id}/prompt-enrichment/first-turn",
            response_model=FirstTurnRead | NaturalTurnRead,
            status_code=201,
        )
        def create_first_turn(
            session_id: UUID,
            request: FirstTurnRequest | NaturalTurnRequest,
            organization_id: AuthorizedOrganization,
            response: Response,
        ):
            response.headers["Cache-Control"] = "no-store, private"
            if isinstance(request, NaturalTurnRequest):

                def controlled_execute(*args):
                    from jewelai_domain.kb_contract import KnowledgeKbError

                    try:
                        if llm_control is None:
                            if conversation_model is not None:
                                from .llm_admin import guard_startup_model

                                guard_startup_model(factory, settings.environment, *args[:3])
                            return execute_natural_turn(*args)
                        return llm_control.run_turn(*args[:4], execute_natural_turn)
                    except KnowledgeKbError:
                        raise HTTPException(
                            503, "Published first-turn Knowledge is unavailable or unqualified"
                        ) from None
                    except (ControlUnavailable, SQLAlchemyError):
                        raise HTTPException(
                            503, "Conversational inference is fenced or unavailable"
                        ) from None

                result, created = checked_natural_call(
                    controlled_execute,
                    prompt_enrichment_service,
                    session_id,
                    organization_id,
                    request,
                    conversation_model,
                )
                response.status_code = (
                    202 if result.delivery_status == "pending" else 201 if created else 200
                )
                return result
            from .kb2_runtime import RetiredKnowledgeContract

            raise RetiredKnowledgeContract(
                "Schema-1 first-turn proof is retired; no records were changed"
            )

        @app.get(
            "/v1/sessions/{session_id}/prompt-enrichment/first-turn",
            response_model=FirstTurnRead | NaturalTurnRead,
        )
        def get_first_turn(
            session_id: UUID,
            organization_id: AuthorizedOrganization,
            response: Response,
            turn_version: Literal["1.0.0", "2.0.0"] = "1.0.0",
        ):
            response.headers["Cache-Control"] = "no-store, private"
            if turn_version == "2.0.0":
                return checked_natural_call(
                    read_natural_turn, prompt_enrichment_service, session_id, organization_id
                )
            from .kb2_runtime import RetiredKnowledgeContract

            raise RetiredKnowledgeContract(
                "Schema-1 first-turn proof is retired; no records were changed"
            )

        @app.get(
            "/v1/sessions/{session_id}/prompt-enrichment/conversation",
            response_model=ConversationResponse,
        )
        def get_prompt_enrichment_conversation(
            session_id: UUID, organization_id: AuthorizedOrganization, response: Response
        ):
            response.headers["Cache-Control"] = "no-store, private"
            return read_conversation(prompt_enrichment_service, session_id, organization_id)

        @app.post(
            "/v1/sessions/{session_id}/prompt-enrichment/continuation-admissions", status_code=201
        )
        async def admit_prompt_enrichment_continuation(
            session_id: UUID,
            request: Request,
            principal: Authenticated,
            organization_id: AuthorizedOrganization,
        ):
            from starlette.concurrency import run_in_threadpool

            from .clarification_f05 import ContinuationAdmissionRequest, decode_continuation_command
            from .continuation_runtime import admit

            try:
                raw = await request.body()
                if len(raw) > 1_048_576:
                    raise ValueError("Continuation command exceeds artifact capacity")
                value = json.loads(raw)
                if not isinstance(value, dict):
                    raise ValueError("Continuation command must be an object")
                command = decode_continuation_command(
                    (Kb2InlineCommand if "source_mode" in value else Kb2Command)
                    if value.get("schema_version") == "4.0.0"
                    else ContinuationAdmissionRequest,
                    raw,
                )
            except (ValueError, TypeError):
                raise ContinuationReadError(
                    422, "invalid_continuation_request", "Invalid continuation admission request"
                ) from None
            if isinstance(command, Kb2Command):
                return await run_in_threadpool(
                    native_call,
                    kb2_native.execute,
                    prompt_enrichment_service,
                    session_id,
                    organization_id,
                    command,
                    principal.principal_id,
                    kind="ADMISSION",
                )
            try:
                return await run_in_threadpool(
                    admit,
                    prompt_enrichment_service,
                    session_id,
                    organization_id,
                    command,
                    principal_id=principal.principal_id,
                )
            except ContinuationReadError:
                raise
            except ValueError:
                raise ContinuationReadError(
                    500, "invalid_durable_history", "Scoped enrichment history failed validation"
                ) from None

        @app.post(
            "/v1/sessions/{session_id}/prompt-enrichment/initial",
            dependencies=[Depends(validate_f04_request_body)],
            response_model=PromptEnrichmentStateResponse | PromptEnrichmentStateResponseV2,
            status_code=201,
        )
        def start_prompt_enrichment(
            session_id: UUID,
            request: PromptEnrichmentInitialRequest | InitialRequestV2,
            organization_id: AuthorizedOrganization,
        ):
            result = prompt_enrichment_service.start_initial_message(
                (
                    InitialEnrichmentRequestV2
                    if isinstance(request, InitialRequestV2)
                    else InitialEnrichmentRequest
                )(
                    **(
                        {"schema_version": "2.0.0"} if isinstance(request, InitialRequestV2) else {}
                    ),
                    session_id=session_id,
                    organization_id=organization_id,
                    expected_revision_id=request.expected_revision_id,
                    message_id=request.message_id,
                )
            )
            return _prompt_enrichment_state(result.workflow)

        @app.get(
            "/v1/sessions/{session_id}/prompt-enrichment/state",
            response_model=PromptEnrichmentStateResponse
            | PromptEnrichmentStateResponseV2
            | ContinuationStateV3
            | Kb2State,
        )
        def get_prompt_enrichment_state(
            session_id: UUID,
            organization_id: AuthorizedOrganization,
            workflow_version: str | None = None,
        ):
            if workflow_version is not None:
                if workflow_version == "4.0.0":
                    return native_call(
                        kb2_native.state, prompt_enrichment_service, session_id, organization_id
                    )
                if workflow_version != "3.0.0":
                    raise ContinuationReadError(
                        409, "unsupported_workflow_version", "Unsupported workflow version"
                    )
                return read_preview(prompt_enrichment_service, session_id, organization_id)
            return _prompt_enrichment_state(
                prompt_enrichment_service.get_current_state(session_id, organization_id)
            )

        @app.post(
            "/v1/sessions/{session_id}/prompt-enrichment/clarification-answers",
            dependencies=[Depends(validate_f04_request_body)],
            response_model=PromptEnrichmentAnswerResponse
            | PromptEnrichmentAnswerResponseV2
            | ContinuationCommandResponseV3
            | Kb2CommandResponse,
        )
        def answer_prompt_enrichment_clarification(
            session_id: UUID,
            request: PromptEnrichmentAnswerRequest
            | ClarificationAnswerRequestV2
            | KeepReleaseAnswerRequest
            | NativeAnswerRequest
            | Kb2Answer
            | Kb2InlineAnswer,
            principal: Authenticated,
            organization_id: AuthorizedOrganization,
        ):
            if isinstance(request, Kb2Answer):
                if request.offer_id is None:
                    require_rounds(session_id, organization_id)
                return native_call(
                    kb2_native.execute,
                    prompt_enrichment_service,
                    session_id,
                    organization_id,
                    request,
                    principal.principal_id,
                    kind="ANSWER",
                )
            if isinstance(request, (KeepReleaseAnswerRequest, NativeAnswerRequest)):
                from .continuation_runtime import answer

                try:
                    return answer(
                        prompt_enrichment_service,
                        session_id,
                        organization_id,
                        request,
                        principal_id=principal.principal_id,
                    )
                except ContinuationReadError:
                    raise
                except ValueError:
                    raise ContinuationReadError(
                        500,
                        "invalid_durable_history",
                        "Scoped enrichment history failed validation",
                    ) from None
            result, state = prompt_enrichment_service.record_persisted_clarification_answer(
                organization_id,
                (
                    PersistedClarificationAnswerRequestV2
                    if isinstance(request, ClarificationAnswerRequestV2)
                    else PersistedClarificationAnswerRequest
                )(
                    **(
                        {
                            "schema_version": "2.0.0",
                            "plan_content_hash": request.plan_content_hash,
                            "selected_option_id": request.selected_option_id,
                        }
                        if isinstance(request, ClarificationAnswerRequestV2)
                        else {}
                    ),
                    session_id=session_id,
                    clarification_plan_id=request.clarification_plan_id,
                    clarification_id=request.clarification_id,
                    decision=request.decision,
                    selected_option=request.selected_option,
                    expected_revision_id=request.expected_revision_id,
                    answer_id=request.answer_id,
                    message_id=request.message_id,
                ),
            )
            return (
                PromptEnrichmentAnswerResponseV2
                if getattr(state, "schema_version", None) == "2.0.0"
                else PromptEnrichmentAnswerResponse
            )(
                **(
                    {"schema_version": "2.0.0"}
                    if getattr(state, "schema_version", None) == "2.0.0"
                    else {}
                ),
                answer_content_hash=result.content_hash,
                outcome=result.outcome.value,
                state=_prompt_enrichment_state(state),
            )

        @app.post(
            "/v1/sessions/{session_id}/prompt-enrichment/corrections",
            dependencies=[Depends(validate_f04_request_body)],
            response_model=PromptEnrichmentCorrectionResponse
            | PromptEnrichmentCorrectionResponseV2
            | ContinuationCommandResponseV3
            | Kb2CommandResponse,
        )
        def correct_prompt_enrichment(
            session_id: UUID,
            request: PromptEnrichmentCorrectionRequest
            | CorrectionRequestV2
            | ContinuationCorrectionRequest
            | Kb2Command
            | Kb2InlineCommand,
            principal: Authenticated,
            organization_id: AuthorizedOrganization,
        ):
            if isinstance(request, Kb2Command):
                return native_call(
                    kb2_native.execute,
                    prompt_enrichment_service,
                    session_id,
                    organization_id,
                    request,
                    principal.principal_id,
                )
            if isinstance(request, ContinuationCorrectionRequest):
                from .continuation_runtime import correct

                try:
                    return correct(
                        prompt_enrichment_service,
                        session_id,
                        organization_id,
                        request,
                        principal_id=principal.principal_id,
                    )
                except ContinuationReadError:
                    raise
                except ValueError:
                    raise ContinuationReadError(
                        500,
                        "invalid_durable_history",
                        "Scoped enrichment history failed validation",
                    ) from None
            result, state = prompt_enrichment_service.apply_persisted_user_correction(
                organization_id,
                (
                    PersistedUserCorrectionRequestV2
                    if isinstance(request, CorrectionRequestV2)
                    else PersistedUserCorrectionRequest
                )(
                    **(
                        {
                            "schema_version": "2.0.0",
                            "expected_enrichment_cycle_id": (request.expected_enrichment_cycle_id),
                            "expected_enrichment_result_hash": (
                                request.expected_enrichment_result_hash
                            ),
                            "expected_clarification_plan_hash": (
                                request.expected_clarification_plan_hash
                            ),
                        }
                        if isinstance(request, CorrectionRequestV2)
                        else {}
                    ),
                    session_id=session_id,
                    expected_revision_id=request.expected_revision_id,
                    message_id=request.message_id,
                ),
            )
            return (
                PromptEnrichmentCorrectionResponseV2
                if getattr(state, "schema_version", None) == "2.0.0"
                else PromptEnrichmentCorrectionResponse
            )(
                **(
                    {"schema_version": "2.0.0"}
                    if getattr(state, "schema_version", None) == "2.0.0"
                    else {}
                ),
                correction_content_hash=result.content_hash,
                outcome=result.outcome.value,
                state=_prompt_enrichment_state(state),
            )

        @app.post(
            "/v1/sessions/{session_id}/prompt-enrichment/clarifications/{cause_id}/resume",
            dependencies=[Depends(validate_f04_request_body)],
            response_model=PromptEnrichmentResumeResponse
            | ContinuationCommandResponseV3
            | Kb2CommandResponse,
        )
        def resume_prompt_enrichment_clarification(
            session_id: UUID,
            cause_id: str,
            request: ResumeRequest
            | KeepReleaseResumeRequest
            | NativeResumeRequest
            | Kb2Resume
            | Kb2InlineResume,
            organization_id: AuthorizedOrganization,
            principal: Authenticated,
        ):
            if isinstance(request, Kb2Resume):
                if request.resume_kind == "NATIVE":
                    require_rounds(session_id, organization_id)
                if cause_id != request.cause_id:
                    raise ContinuationReadError(
                        409, "clarification_conflict", "Resume frame differs"
                    )
                return native_call(
                    kb2_native.execute,
                    prompt_enrichment_service,
                    session_id,
                    organization_id,
                    request,
                    principal.principal_id,
                    kind="RESUME",
                )
            if isinstance(request, (KeepReleaseResumeRequest, NativeResumeRequest)):
                if (request.resume_kind == "KEEP_RELEASE" and cause_id != request.intent_id) or (
                    request.resume_kind == "NATIVE" and cause_id != request.cause_id
                ):
                    raise ContinuationReadError(
                        409, "clarification_conflict", "Resume target differs from request"
                    )
                from .continuation_runtime import resume

                try:
                    return resume(
                        prompt_enrichment_service,
                        session_id,
                        organization_id,
                        request,
                        principal_id=principal.principal_id,
                    )
                except ContinuationReadError:
                    raise
                except ValueError:
                    raise ContinuationReadError(
                        500, "invalid_history", "Continuation history is invalid"
                    ) from None
            result, state = prompt_enrichment_service.resume_clarification(
                session_id, organization_id, cause_id, request
            )
            return {
                "result": result.model_dump(mode="json"),
                "state": _prompt_enrichment_state(state).model_dump(mode="json"),
            }

        @app.get(
            "/v1/sessions/{session_id}/prompt-enrichment/final-output",
            response_model=PromptEnrichmentFinalOutputResponse
            | PromptEnrichmentFinalOutputResponseV3
            | CanonicalFinalPromptAssemblyV4
            | Kb2Output,
        )
        def get_prompt_enrichment_final_output(
            session_id: UUID,
            organization_id: AuthorizedOrganization,
            output_version: str | None = None,
            projection: str | None = None,
            if_match: Annotated[str | None, Header(alias="If-Match")] = None,
        ):
            if output_version is not None:
                if output_version == "7.0.0":
                    return native_call(
                        kb2_native.output,
                        prompt_enrichment_service,
                        session_id,
                        organization_id,
                        if_match,
                    )
                if output_version != "4.0.0":
                    raise ContinuationReadError(
                        409, "unsupported_output_version", "Unsupported output version"
                    )
                return read_preview(
                    prompt_enrichment_service,
                    session_id,
                    organization_id,
                    final=True,
                    if_match=if_match,
                    projection=projection,
                )
            state = prompt_enrichment_service.get_current_state(session_id, organization_id)
            if state.final_output is None or state.status.value == "final_output_blocked":
                raise PromptEnrichmentRuntimeError(
                    PromptEnrichmentRuntimeErrorCode.FINAL_OUTPUT_BLOCKED,
                    "Provider-neutral final output is not ready",
                )
            return (
                PromptEnrichmentFinalOutputResponseV3
                if getattr(state, "schema_version", None) == "2.0.0"
                else PromptEnrichmentFinalOutputResponse
            )(
                **(
                    {"schema_version": "3.0.0"}
                    if getattr(state, "schema_version", None) == "2.0.0"
                    else {}
                ),
                description=state.final_output.description,
                internal_final_prompt=state.final_output.internal_final_prompt,
            )

    return app


def _error_response(
    status_code: int, code: str, detail: str, *, headers: dict[str, str] | None = None
):
    from fastapi.responses import JSONResponse

    return JSONResponse(
        status_code=status_code,
        content={"error": code, "detail": detail},
        headers=headers,
    )


def _prompt_enrichment_state(
    state: PromptEnrichmentWorkflowState,
) -> PromptEnrichmentStateResponse:
    plan = state.clarification_plan
    final = state.final_output
    if getattr(state, "schema_version", None) == "2.0.0":
        return PromptEnrichmentStateResponseV2(
            schema_version="2.0.0",
            contract_profile=state.contract_profile,
            current_plan_version="2.0.0",
            authoritative_revision_id=state.authoritative_revision_id,
            enrichment_cycle_id=state.enrichment_cycle_id,
            enrichment_cycle_number=state.enrichment_cycle_number,
            knowledge_release=state.knowledge_release,
            status=state.status.value,
            clarification_plan_id=state.clarification_plan_id,
            clarification_plan_content_hash=plan.content_hash,
            clarification_questions=plan.questions,
            can_continue_without_answers=plan.can_continue_without_answers,
            description=final.description,
            internal_final_prompt_content_hash=final.internal_final_prompt.content_hash,
            internal_final_prompt_readiness=final.internal_final_prompt.readiness.value,
            preparation_expectations=state.preparation_expectations,
            can_prepare=state.can_prepare,
            availability_overlay_hash=state.availability_overlay_hash,
            effective_unresolved_frontier_hash=state.effective_unresolved_frontier_hash,
            current_unresolved_causal_summaries=state.current_unresolved_causal_summaries,
        )
    return PromptEnrichmentStateResponse(
        authoritative_revision_id=state.authoritative_revision_id,
        enrichment_cycle_id=state.enrichment_cycle_id,
        enrichment_cycle_number=state.enrichment_cycle_number,
        knowledge_release=state.knowledge_release,
        status=state.status.value,
        clarification_plan_id=state.clarification_plan_id,
        clarification_plan_content_hash=plan.content_hash if plan is not None else None,
        clarification_questions=(
            tuple(
                PromptEnrichmentQuestionResponse(
                    clarification_id=question.clarification_id,
                    semantic_question_id=question.semantic_question_id.value,
                    category=question.category.value,
                    importance=question.importance.value,
                    text=question.text,
                    target=question.target.value,
                    options=tuple(
                        PromptEnrichmentOptionResponse(value=item.value, label=item.label)
                        for item in question.options
                    ),
                )
                for question in plan.questions
            )
            if plan is not None
            else ()
        ),
        can_continue_without_answers=(
            plan.can_continue_without_answers if plan is not None else None
        ),
        description=final.description if final is not None else None,
        internal_final_prompt_content_hash=(
            final.internal_final_prompt.content_hash if final is not None else None
        ),
        internal_final_prompt_readiness=(
            final.internal_final_prompt.readiness.value if final is not None else None
        ),
        preparation_expectations=state.preparation_expectations,
        can_prepare=state.can_prepare,
    )


def _prompt_enrichment_error(code: PromptEnrichmentRuntimeErrorCode) -> tuple[int, str]:
    mapping = {
        PromptEnrichmentRuntimeErrorCode.SESSION_NOT_FOUND: (404, "not_found"),
        PromptEnrichmentRuntimeErrorCode.STALE_REVISION: (409, "stale_revision"),
        PromptEnrichmentRuntimeErrorCode.CONCURRENT_CONFLICT: (409, "concurrent_conflict"),
        PromptEnrichmentRuntimeErrorCode.CLARIFICATION_CONFLICT: (
            409,
            "clarification_conflict",
        ),
        PromptEnrichmentRuntimeErrorCode.CORRECTION_CONFLICT: (409, "correction_conflict"),
        PromptEnrichmentRuntimeErrorCode.STALE_CLARIFICATION_PLAN: (
            409,
            "stale_clarification_plan",
        ),
        PromptEnrichmentRuntimeErrorCode.INVALID_CLARIFICATION_ANSWER: (
            422,
            "invalid_clarification_answer",
        ),
        PromptEnrichmentRuntimeErrorCode.INVALID_CLARIFICATION_DECISION: (
            422,
            "invalid_clarification_decision",
        ),
        PromptEnrichmentRuntimeErrorCode.INVALID_CLARIFICATION_OPTION: (
            422,
            "invalid_clarification_option",
        ),
        PromptEnrichmentRuntimeErrorCode.INVALID_CORRECTION: (422, "invalid_correction"),
        PromptEnrichmentRuntimeErrorCode.INVALID_CLARIFICATION_PLAN: (
            409,
            "invalid_clarification_plan",
        ),
        PromptEnrichmentRuntimeErrorCode.INVALID_KNOWLEDGE_RELEASE: (
            503,
            "knowledge_release_unavailable",
        ),
        PromptEnrichmentRuntimeErrorCode.ARTIFACT_MISMATCH: (409, "artifact_mismatch"),
        PromptEnrichmentRuntimeErrorCode.ENRICHMENT_CYCLE_MISMATCH: (
            409,
            "enrichment_cycle_mismatch",
        ),
        PromptEnrichmentRuntimeErrorCode.FINAL_OUTPUT_BLOCKED: (
            409,
            "final_output_not_ready",
        ),
        PromptEnrichmentRuntimeErrorCode.INVALID_HISTORY: (500, "invalid_durable_history"),
    }
    return mapping[code]


def _asset_content_type(value: str | None) -> AssetContentType:
    try:
        return AssetContentType(value)
    except (TypeError, ValueError) as exc:
        raise UnsupportedAssetMediaTypeError("Unsupported Asset media type") from exc


async def _read_bounded_upload(file: UploadFile, max_bytes: int) -> bytes:
    content = bytearray()
    try:
        while len(content) <= max_bytes:
            remaining = max_bytes + 1 - len(content)
            chunk = await file.read(min(UPLOAD_READ_CHUNK_BYTES, remaining))
            if not chunk:
                break
            content.extend(chunk)
            if len(content) > max_bytes:
                raise AssetTooLargeError("Asset upload exceeds configured limit")
    finally:
        await file.close()
    return bytes(content)
