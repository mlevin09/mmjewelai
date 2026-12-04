"""Scoped repositories and atomic revision compare-and-swap."""

import hashlib
import json
from contextlib import contextmanager, nullcontext
from dataclasses import dataclass
from datetime import UTC, datetime
from functools import cached_property
from uuid import UUID

from jewelai_assets import (
    Asset,
    AssetConflictError,
    AssetErrorCode,
    AssetKind,
    AssetLineageError,
    AssetStatus,
    validate_asset_object_key,
)
from jewelai_auth import (
    AuthorizationDeniedError,
    LastOwnerError,
    MembershipConflictError,
    MembershipNotFoundError,
    MembershipRole,
    VerifiedIdentity,
)
from jewelai_domain.clarification_state import (
    EvidenceScope,
    evidence_hash,
    validate_availability_overlay,
)
from jewelai_domain.knowledge_record_binding import (
    AnyActiveKnowledge,
    AnyKnowledgeStore,
    AnyValidationReport,
    KnowledgeReleaseBinding,
    bind_verified_release,
    knowledge_store_version,
)
from jewelai_domain.models_v1_1 import (
    AnyDesignRevision,
    DesignRevisionV1_1,
    migrate_design_revision_v1_to_v1_1,
    validate_design_revision,
)
from jewelai_domain.reference_bindings import ReferenceBinding
from jewelai_domain.visualization_verification import VisualizationVerificationResult
from jewelai_generation_queue import GenerationTaskEnvelope, PendingGenerationDispatch
from jewelai_model_gateway import (
    GenerationErrorCode,
    GenerationRequest,
    GenerationResult,
    GenerationRun,
    GenerationStatus,
    validate_generation_result,
)
from jewelai_prompts import (
    AnyPromptEnrichmentResult,
    CompiledPrompt,
)
from jewelai_prompts import (
    decode_prompt_enrichment_result as _decode_legacy_enrichment,
)
from jewelai_prompts.enrichment import decode_f04_prompt_enrichment_result
from pydantic import ValidationError
from sqlalchemy import func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, sessionmaker

from .models import (
    AssetRow,
    AuthPrincipalRow,
    ClarificationAnswerRow,
    ClarificationPlanRow,
    DesignSessionRow,
    EnrichmentCycleRow,
    GenerationDispatchOutboxRow,
    GenerationRunRow,
    InitialConversationTurnRow,
    IterativeEditRow,
    KnowledgeReleaseBindingRow,
    MessageRow,
    OrganizationMembershipRow,
    OrganizationRow,
    ProjectRow,
    PromptRevisionRow,
    QuestionEventRow,
    ReferenceBindingRow,
    SpecificationRevisionRow,
    UserCorrectionRow,
    VisualizationIterationRow,
    VisualizationSelectionRow,
    VisualizationVerificationRow,
)


def _decode_enrichment_payload(value):
    payload = value.model_dump(mode="json") if hasattr(value, "model_dump") else value
    if isinstance(payload, dict) and payload.get("enrichment_version") == "3.0.0":
        from jewelai_prompts.continuation import ContinuationEnrichmentResult

        return ContinuationEnrichmentResult.model_validate(payload)
    if isinstance(payload, dict) and payload.get("enrichment_version") == "2.0.0":
        return decode_f04_prompt_enrichment_result(payload)
    return _decode_legacy_enrichment(payload)


class PersistenceError(RuntimeError):
    """Base error that is safe for the application layer to classify."""


class NotFoundError(PersistenceError):
    pass


class OwnershipMismatchError(NotFoundError):
    """Scoped lookup failed; intentionally indistinguishable from not found at HTTP boundary."""


class StaleRevisionError(PersistenceError):
    pass


class DuplicateRevisionError(PersistenceError):
    pass


class GenerationStateConflictError(PersistenceError):
    pass


class SessionDeletionConflictError(PersistenceError):
    pass


class GenerationRetryNotAllowedError(GenerationStateConflictError):
    pass


class VisualizationSelectionConflictError(GenerationStateConflictError):
    pass


class KnowledgeReleasePinConflictError(PersistenceError):
    pass


class EnrichmentCycleConflictError(PersistenceError):
    pass


class UnsupportedWorkflowVersionError(PersistenceError):
    pass


class EnrichmentIntegrityError(PersistenceError):
    pass


class ReferenceBindingConflictError(PersistenceError):
    pass


class ReferenceBindingIntegrityError(PersistenceError):
    pass


class VisualizationVerificationConflictError(PersistenceError):
    pass


class VisualizationVerificationIntegrityError(PersistenceError):
    pass


class ClarificationDecisionConflictError(PersistenceError):
    pass


class ClarificationDecisionIntegrityError(PersistenceError):
    pass


class ClarificationPlanConflictError(PersistenceError):
    pass


class ClarificationPlanIntegrityError(PersistenceError):
    pass


class UserCorrectionConflictError(PersistenceError):
    pass


class UserCorrectionIntegrityError(PersistenceError):
    pass


@dataclass(frozen=True)
class StaleGenerationRunCandidate:
    generation_run_id: UUID
    session_id: UUID
    organization_id: UUID
    started_at: datetime


@dataclass(frozen=True)
class GenerationRetryCreation:
    run: GenerationRun
    dispatch: PendingGenerationDispatch | None
    created: bool


@dataclass(frozen=True)
class GenerationAssetMaintenanceCandidate:
    run: GenerationRun
    organization_id: UUID
    project_id: UUID


@dataclass(frozen=True)
class VisualizationIterationRecord:
    iteration_id: UUID
    session_id: UUID
    prompt_revision_id: UUID
    prompt_content_hash: str
    created_at: datetime
    runs: tuple[GenerationRun, ...]
    assets: tuple[Asset, ...]
    decision: str | None
    selected_asset_id: UUID | None
    selected_by_principal_id: UUID | None
    selected_at: datetime | None
    iterative_edit_id: UUID | None = None
    source_asset_id: UUID | None = None
    starting_revision_id: UUID | None = None
    change_message_id: UUID | None = None


@dataclass(frozen=True)
class IterativeEditRecord:
    edit_id: UUID
    session_id: UUID
    source_asset_id: UUID
    starting_revision_id: UUID
    initial_message_id: UUID
    created_at: datetime
    iteration_id: UUID | None


@dataclass(frozen=True)
class GenerationEditContextRecord:
    source_asset: Asset
    change_request: str


@dataclass(frozen=True)
class KnowledgeReleasePinRecord:
    session_id: UUID
    package_id: str
    artifact_version: str
    runtime_sha256: str
    validation_report_sha256: str
    binding: KnowledgeReleaseBinding | None = None

    def restore_verified_runtime(
        self,
        artifact_store: AnyKnowledgeStore,
        *,
        active_release: AnyActiveKnowledge | object,
        validation_report: AnyValidationReport | object,
    ) -> AnyActiveKnowledge:
        expected_version = self.binding.knowledge_contract_version if self.binding else "1.0.0"
        if knowledge_store_version(artifact_store) != expected_version:
            raise KnowledgeReleasePinConflictError("Knowledge contract does not match session pin")
        if self.binding is not None:
            actual = bind_verified_release(
                artifact_store,
                self.package_id,
                self.artifact_version,
                active_release=active_release,
                validation_report=validation_report,
            )
            if actual != self.binding:
                raise KnowledgeReleasePinConflictError("Knowledge binding evidence mismatch")
        verified = artifact_store.load_active_runtime(
            self.package_id,
            self.artifact_version,
            active_release=active_release,
            validation_report=validation_report,
        )
        if (
            verified.runtime_sha256 != self.runtime_sha256
            or verified.validation_report_sha256 != self.validation_report_sha256
        ):
            raise KnowledgeReleasePinConflictError(
                "verified Knowledge release does not match the persisted session pin"
            )
        return verified


@dataclass(frozen=True)
class EnrichmentCycleRecord:
    enrichment_cycle_id: UUID
    session_id: UUID
    cycle_number: int
    specification_revision_id: UUID
    release_pin: KnowledgeReleasePinRecord
    result: AnyPromptEnrichmentResult
    created_at: datetime
    source_contract: str | None = None


@dataclass(frozen=True)
class ClarificationAnswerRecord:
    answer_record_id: UUID
    clarification_plan_id: UUID | None
    session_id: UUID
    plan_content_hash: str
    clarification_id: str
    previous_revision_id: UUID
    new_revision_id: UUID | None
    answer_hash: str
    result_payload: dict
    content_hash: str
    created_at: datetime


@dataclass(frozen=True)
class ClarificationPlanRecord:
    clarification_plan_id: UUID
    organization_id: UUID
    session_id: UUID
    enrichment_cycle_id: UUID
    specification_revision_id: UUID
    plan_payload: dict
    content_hash: str
    created_at: datetime


@dataclass(frozen=True)
class UserCorrectionRecord:
    correction_record_id: UUID
    session_id: UUID
    source_kind: str
    source_message_id: str
    previous_revision_id: UUID
    new_revision_id: UUID | None
    previous_enrichment_cycle_id: UUID
    next_enrichment_cycle_id: UUID
    semantic_hash: str
    result_payload: dict
    content_hash: str
    created_at: datetime


class PersistenceRepository:
    def __init__(self, session_factory: sessionmaker[Session]):
        self._session_factory = session_factory

    @cached_property
    def current_role_registry(self):
        """Cache only the reader binding, never definitions or their revisions.

        A locked_reader supplies its existing non-owning Session context here,
        so role reads cannot close/rollback the caller's transaction.
        """
        from .roles import database_role_registry

        return database_role_registry(self._session_factory)

    def create_organization(
        self, organization_id: UUID, name: str, created_at: datetime
    ) -> OrganizationRow:
        with self._session_factory.begin() as db:
            row = OrganizationRow(organization_id=organization_id, name=name, created_at=created_at)
            db.add(row)
        return row

    def get_or_create_principal(
        self,
        identity: VerifiedIdentity,
        principal_id: UUID,
        now: datetime,
    ) -> AuthPrincipalRow:
        identity = VerifiedIdentity.model_validate(identity)
        for attempt in range(2):
            try:
                with self._session_factory.begin() as db:
                    row = db.scalar(
                        select(AuthPrincipalRow).where(
                            AuthPrincipalRow.issuer == identity.issuer,
                            AuthPrincipalRow.subject == identity.subject,
                        )
                    )
                    if row is None:
                        row = AuthPrincipalRow(
                            principal_id=principal_id,
                            issuer=identity.issuer,
                            subject=identity.subject,
                            email=identity.email,
                            display_name=identity.display_name,
                            created_at=now,
                            updated_at=now,
                        )
                        db.add(row)
                    elif row.email != identity.email or row.display_name != identity.display_name:
                        row.email = identity.email
                        row.display_name = identity.display_name
                        row.updated_at = now
                return row
            except IntegrityError:
                if attempt:
                    raise
        raise AssertionError("Principal resolution retry was not reached")

    def get_principal(self, principal_id: UUID) -> AuthPrincipalRow:
        with self._session_factory() as db:
            row = db.get(AuthPrincipalRow, principal_id)
            if row is None:
                raise MembershipNotFoundError("Principal not found")
            db.expunge(row)
            return row

    def create_organization_with_owner(
        self,
        organization_id: UUID,
        name: str,
        principal_id: UUID,
        created_at: datetime,
    ) -> OrganizationRow:
        with self._session_factory.begin() as db:
            if db.get(AuthPrincipalRow, principal_id) is None:
                raise MembershipNotFoundError("Principal not found")
            row = OrganizationRow(organization_id=organization_id, name=name, created_at=created_at)
            db.add(row)
            db.flush()
            db.add(
                OrganizationMembershipRow(
                    organization_id=organization_id,
                    principal_id=principal_id,
                    role=MembershipRole.OWNER.value,
                    created_at=created_at,
                    updated_at=created_at,
                )
            )
        return row

    def get_membership(
        self, organization_id: UUID, principal_id: UUID
    ) -> OrganizationMembershipRow:
        with self._session_factory() as db:
            row = db.get(OrganizationMembershipRow, (organization_id, principal_id))
            if row is None:
                raise MembershipNotFoundError("Organization membership not found")
            db.expunge(row)
            return row

    def list_principal_memberships(
        self, principal_id: UUID
    ) -> tuple[tuple[OrganizationMembershipRow, OrganizationRow], ...]:
        with self._session_factory() as db:
            rows = db.execute(
                select(OrganizationMembershipRow, OrganizationRow)
                .join(
                    OrganizationRow,
                    OrganizationRow.organization_id == OrganizationMembershipRow.organization_id,
                )
                .where(OrganizationMembershipRow.principal_id == principal_id)
                .order_by(
                    OrganizationMembershipRow.created_at,
                    OrganizationMembershipRow.organization_id,
                )
            ).all()
            for membership, organization in rows:
                db.expunge(membership)
                db.expunge(organization)
            return tuple(rows)

    def list_organization_memberships(
        self, organization_id: UUID
    ) -> tuple[tuple[OrganizationMembershipRow, AuthPrincipalRow], ...]:
        with self._session_factory() as db:
            if db.get(OrganizationRow, organization_id) is None:
                raise MembershipNotFoundError("Organization not found")
            rows = db.execute(
                select(OrganizationMembershipRow, AuthPrincipalRow)
                .join(
                    AuthPrincipalRow,
                    AuthPrincipalRow.principal_id == OrganizationMembershipRow.principal_id,
                )
                .where(OrganizationMembershipRow.organization_id == organization_id)
                .order_by(
                    OrganizationMembershipRow.created_at,
                    OrganizationMembershipRow.principal_id,
                )
            ).all()
            for membership, principal in rows:
                db.expunge(membership)
                db.expunge(principal)
            return tuple(rows)

    def add_membership(
        self,
        organization_id: UUID,
        principal_id: UUID,
        role: MembershipRole,
        now: datetime,
    ) -> OrganizationMembershipRow:
        try:
            with self._session_factory.begin() as db:
                if db.get(OrganizationRow, organization_id) is None:
                    raise MembershipNotFoundError("Organization not found")
                if db.get(AuthPrincipalRow, principal_id) is None:
                    raise MembershipNotFoundError("Principal not found")
                row = OrganizationMembershipRow(
                    organization_id=organization_id,
                    principal_id=principal_id,
                    role=MembershipRole(role).value,
                    created_at=now,
                    updated_at=now,
                )
                db.add(row)
            return row
        except IntegrityError as exc:
            raise MembershipConflictError("Principal is already an organization member") from exc

    def update_membership_role(
        self,
        organization_id: UUID,
        principal_id: UUID,
        role: MembershipRole,
        now: datetime,
    ) -> OrganizationMembershipRow:
        with self._session_factory.begin() as db:
            organization = db.scalar(
                select(OrganizationRow)
                .where(OrganizationRow.organization_id == organization_id)
                .with_for_update()
            )
            if organization is None:
                raise MembershipNotFoundError("Organization not found")
            row = db.get(OrganizationMembershipRow, (organization_id, principal_id))
            if row is None:
                raise MembershipNotFoundError("Organization membership not found")
            target = MembershipRole(role)
            if row.role == MembershipRole.OWNER.value and target is not MembershipRole.OWNER:
                self._require_another_owner(db, organization_id, principal_id)
            row.role = target.value
            row.updated_at = now
        return row

    def delete_membership(self, organization_id: UUID, principal_id: UUID) -> None:
        with self._session_factory.begin() as db:
            organization = db.scalar(
                select(OrganizationRow)
                .where(OrganizationRow.organization_id == organization_id)
                .with_for_update()
            )
            if organization is None:
                raise MembershipNotFoundError("Organization not found")
            row = db.get(OrganizationMembershipRow, (organization_id, principal_id))
            if row is None:
                raise MembershipNotFoundError("Organization membership not found")
            if row.role == MembershipRole.OWNER.value:
                self._require_another_owner(db, organization_id, principal_id)
            db.delete(row)

    @staticmethod
    def _require_another_owner(db: Session, organization_id: UUID, principal_id: UUID) -> None:
        count = db.scalar(
            select(func.count())
            .select_from(OrganizationMembershipRow)
            .where(
                OrganizationMembershipRow.organization_id == organization_id,
                OrganizationMembershipRow.role == MembershipRole.OWNER.value,
                OrganizationMembershipRow.principal_id != principal_id,
            )
        )
        if not count:
            raise LastOwnerError("Organization must retain at least one owner")

    def create_project(
        self,
        project_id: UUID,
        organization_id: UUID,
        name: str,
        created_at: datetime,
    ) -> ProjectRow:
        with self._session_factory.begin() as db:
            if db.get(OrganizationRow, organization_id) is None:
                raise NotFoundError("Organization not found")
            row = ProjectRow(
                project_id=project_id,
                organization_id=organization_id,
                name=name,
                created_at=created_at,
            )
            db.add(row)
        return row

    def get_project(self, project_id: UUID, organization_id: UUID) -> ProjectRow:
        with self._session_factory() as db:
            row = db.scalar(
                select(ProjectRow).where(
                    ProjectRow.project_id == project_id,
                    ProjectRow.organization_id == organization_id,
                )
            )
            if row is None:
                raise OwnershipMismatchError("Project not found in organization scope")
            db.expunge(row)
            return row

    def list_projects(self, organization_id: UUID) -> tuple[ProjectRow, ...]:
        with self._session_factory() as db:
            if db.get(OrganizationRow, organization_id) is None:
                raise NotFoundError("Organization not found")
            rows = db.scalars(
                select(ProjectRow)
                .where(ProjectRow.organization_id == organization_id)
                .order_by(ProjectRow.created_at, ProjectRow.project_id)
            ).all()
            for row in rows:
                db.expunge(row)
            return tuple(rows)

    def create_design_session(
        self,
        row: DesignSessionRow,
        initial_revision: AnyDesignRevision | object,
        *,
        organization_id: UUID,
    ) -> DesignSessionRow:
        revision = validate_design_revision(initial_revision)
        if row.current_revision_id != revision.revision_id:
            raise ValueError("Session current revision must match the initial revision")
        with self._session_factory.begin() as db:
            project = db.scalar(
                select(ProjectRow).where(
                    ProjectRow.project_id == row.project_id,
                    ProjectRow.organization_id == organization_id,
                )
            )
            if project is None:
                raise OwnershipMismatchError("Project not found in organization scope")
            db.add(row)
            db.add(self._revision_row(row.session_id, revision))
        return row

    def get_design_session(self, session_id: UUID, organization_id: UUID) -> DesignSessionRow:
        with self._session_factory() as db:
            row = db.scalar(self._scoped_session_query(session_id, organization_id))
            if row is None:
                raise OwnershipMismatchError("Session not found in organization scope")
            db.expunge(row)
            return row

    def retire_design_session(self, session_id, organization_id, principal_id, deleted_at):
        """Owner-approved logical deletion. No history/asset DELETE or external work."""
        with self._session_factory.begin() as db:
            # Same organization → session lock order as native writes; role revocation
            # and new generation/retry must serialize with the retirement decision.
            db.scalar(
                select(OrganizationRow)
                .where(OrganizationRow.organization_id == organization_id)
                .with_for_update(key_share=True)
            )
            membership = db.get(OrganizationMembershipRow, (organization_id, principal_id))
            if membership is None:
                raise MembershipNotFoundError("Organization membership not found")
            if membership.role not in {MembershipRole.OWNER.value, MembershipRole.ADMIN.value}:
                raise AuthorizationDeniedError(
                    "Only organization owners/admins may delete sessions"
                )
            row = db.scalar(
                self._scoped_session_query(
                    session_id, organization_id, include_deleted=True
                ).with_for_update()
            )
            if row is None:
                raise OwnershipMismatchError("Session not found in organization scope")
            if row.deleted_at is not None:
                return
            runs = db.scalars(
                select(GenerationRunRow).where(GenerationRunRow.session_id == session_id)
            ).all()
            for run in runs:
                if run.status not in {
                    GenerationStatus.SUCCEEDED.value,
                    GenerationStatus.FAILED.value,
                }:
                    raise SessionDeletionConflictError("Generation is still active")
                if run.status == GenerationStatus.SUCCEEDED.value:
                    result = self._generation_run(run).result
                    assets = {
                        a.generation_output_ordinal: a
                        for a in db.scalars(
                            select(AssetRow).where(
                                AssetRow.generation_run_id == run.generation_run_id
                            )
                        )
                    }
                    if result is None or any(
                        output.ordinal not in assets
                        or assets[output.ordinal].status
                        not in {AssetStatus.READY.value, AssetStatus.FAILED.value}
                        for output in result.outputs
                    ):
                        raise SessionDeletionConflictError("Generated assets are still finalizing")
            row.deleted_at = deleted_at
            row.deleted_by_principal_id = principal_id

    def list_design_sessions(
        self, project_id: UUID, organization_id: UUID
    ) -> tuple[DesignSessionRow, ...]:
        with self._session_factory() as db:
            project = db.scalar(
                select(ProjectRow).where(
                    ProjectRow.project_id == project_id,
                    ProjectRow.organization_id == organization_id,
                )
            )
            if project is None:
                raise OwnershipMismatchError("Project not found in organization scope")
            rows = db.scalars(
                select(DesignSessionRow)
                .where(
                    DesignSessionRow.project_id == project_id, DesignSessionRow.deleted_at.is_(None)
                )
                .order_by(DesignSessionRow.created_at, DesignSessionRow.session_id)
            ).all()
            for row in rows:
                db.expunge(row)
            return tuple(rows)

    def get_current_revision(self, session_id: UUID, organization_id: UUID) -> AnyDesignRevision:
        session = self.get_design_session(session_id, organization_id)
        return self.get_revision(session_id, session.current_revision_id, organization_id)

    def list_revisions(
        self, session_id: UUID, organization_id: UUID
    ) -> tuple[AnyDesignRevision, ...]:
        self.get_design_session(session_id, organization_id)
        with self._session_factory() as db:
            rows = db.scalars(
                select(SpecificationRevisionRow)
                .where(SpecificationRevisionRow.session_id == session_id)
                .order_by(SpecificationRevisionRow.revision_number)
            ).all()
            return tuple(self._domain_revision(row) for row in rows)

    def get_revision(
        self, session_id: UUID, revision_id: UUID, organization_id: UUID
    ) -> AnyDesignRevision:
        self.get_design_session(session_id, organization_id)
        with self._session_factory() as db:
            row = db.scalar(
                select(SpecificationRevisionRow).where(
                    SpecificationRevisionRow.session_id == session_id,
                    SpecificationRevisionRow.revision_id == revision_id,
                )
            )
            if row is None:
                raise NotFoundError("Revision not found")
            return self._domain_revision(row)

    def append_revision_cas(
        self,
        session_id: UUID,
        organization_id: UUID,
        expected_revision_id: UUID,
        revision: AnyDesignRevision | object,
    ) -> AnyDesignRevision:
        revision = validate_design_revision(revision)
        if revision.parent_revision_id != expected_revision_id:
            raise ValueError("New revision parent must equal expected revision")
        try:
            with self._session_factory.begin() as db:
                session = db.scalar(
                    self._scoped_session_query(session_id, organization_id).with_for_update()
                )
                if session is None:
                    raise StaleRevisionError(
                        "Current revision changed or session is outside organization scope"
                    )
                self._require_native_workflow(db, session_id)
                parent = db.scalar(
                    select(SpecificationRevisionRow).where(
                        SpecificationRevisionRow.session_id == session_id,
                        SpecificationRevisionRow.revision_id == expected_revision_id,
                    )
                )
                if (
                    parent is None
                    or revision.design_id != parent.design_id
                    or revision.revision != parent.revision_number + 1
                    or revision.schema_version != parent.schema_version
                ):
                    raise DuplicateRevisionError(
                        "Revision must continue the stored design, schema, and sequence"
                    )
                scoped_projects = select(ProjectRow.project_id).where(
                    ProjectRow.organization_id == organization_id
                )
                result = db.execute(
                    update(DesignSessionRow)
                    .where(
                        DesignSessionRow.session_id == session_id,
                        DesignSessionRow.project_id.in_(scoped_projects),
                        DesignSessionRow.current_revision_id == expected_revision_id,
                    )
                    .values(
                        current_revision_id=revision.revision_id,
                        updated_at=revision.created_at,
                    )
                )
                if result.rowcount != 1:
                    raise StaleRevisionError(
                        "Current revision changed or session is outside organization scope"
                    )
                db.add(self._revision_row(session_id, revision))
        except IntegrityError as exc:
            raise DuplicateRevisionError(
                "Revision lineage violates a uniqueness constraint"
            ) from exc
        return revision

    def upgrade_design_session_schema_v1_1(
        self,
        session_id: UUID,
        organization_id: UUID,
        expected_revision_id: UUID,
        revision: DesignRevisionV1_1 | object,
    ) -> DesignRevisionV1_1:
        """Atomically append the explicit v1.0 -> v1.1 migration revision."""
        revision = DesignRevisionV1_1.model_validate(revision)
        if revision.parent_revision_id != expected_revision_id:
            raise ValueError("Schema migration parent must equal expected revision")
        try:
            with self._session_factory.begin() as db:
                session = db.scalar(
                    self._scoped_session_query(session_id, organization_id).with_for_update()
                )
                if session is None:
                    raise OwnershipMismatchError("Session not found in organization scope")
                self._require_native_workflow(db, session_id)
                if session.current_revision_id != expected_revision_id:
                    raise StaleRevisionError("Current revision changed before schema migration")
                if session.design_schema_version != "1.0.0":
                    raise DuplicateRevisionError("Session is not pinned to Design Schema v1.0.0")
                parent = self._locked_revision(db, session_id, expected_revision_id)
                if (
                    parent.schema_version != "1.0.0"
                    or revision.schema_version != "1.1.0"
                    or revision.design_id != parent.design_id
                    or revision.revision != parent.revision_number + 1
                ):
                    raise DuplicateRevisionError(
                        "Schema migration must continue the stored v1.0 design as v1.1"
                    )
                # Derive from the locked, persisted snapshot, never a caller's copy.
                # Only new revision metadata may vary; the complete nested design
                # and the canonical migration's edit event must remain equivalent.
                expected = migrate_design_revision_v1_to_v1_1(
                    self._domain_revision(parent),
                    revision_id=revision.revision_id,
                    created_at=revision.created_at,
                    source=revision.event.source,
                    reason=revision.event.reason,
                )
                if revision != expected:
                    raise DuplicateRevisionError(
                        "Schema migration must equal the canonical stored-parent migration"
                    )
                db.add(self._revision_row(session_id, revision))
                session.current_revision_id = revision.revision_id
                session.design_schema_version = "1.1.0"
                session.updated_at = revision.created_at
        except IntegrityError as exc:
            raise DuplicateRevisionError(
                "Schema migration revision violates a uniqueness constraint"
            ) from exc
        return revision

    def create_message(
        self,
        row: MessageRow,
        organization_id: UUID,
        *,
        first_turn_revision_id: UUID | None = None,
    ) -> MessageRow:
        with self._session_factory.begin() as db:
            scoped = db.scalar(
                self._scoped_session_query(row.session_id, organization_id).with_for_update()
            )
            if scoped is None:
                raise OwnershipMismatchError("Session not found in organization scope")
            if row.actor != "user":
                raise ValueError("Parser Proposal v1 persists user messages only")
            if first_turn_revision_id is not None:
                self._require_native_workflow(db, row.session_id)
                if (scoped.question_artifact_version, scoped.rules_artifact_version) != (
                    "2.0.0",
                    "2.0.0",
                ):
                    raise ValueError("ST-01 requires the retained F profile")
                if scoped.current_revision_id != first_turn_revision_id:
                    raise StaleRevisionError("Product State changed before first-turn Message")
                if (
                    any(
                        (
                            scoped.knowledge_package_id,
                            scoped.knowledge_artifact_version,
                            scoped.knowledge_runtime_sha256,
                            scoped.knowledge_validation_report_sha256,
                        )
                    )
                    or db.scalar(
                        select(EnrichmentCycleRow.enrichment_cycle_id)
                        .where(EnrichmentCycleRow.session_id == row.session_id)
                        .limit(1)
                    )
                    is not None
                ):
                    raise StaleRevisionError("First-turn Message requires an uninitialized session")
            db.add(row)
        return row

    def get_message(self, session_id: UUID, message_id: UUID, organization_id: UUID) -> MessageRow:
        with self._session_factory() as db:
            row = db.scalar(
                select(MessageRow)
                .join(DesignSessionRow, DesignSessionRow.session_id == MessageRow.session_id)
                .join(ProjectRow, ProjectRow.project_id == DesignSessionRow.project_id)
                .where(
                    MessageRow.message_id == message_id,
                    MessageRow.session_id == session_id,
                    ProjectRow.organization_id == organization_id,
                )
            )
            if row is None:
                raise OwnershipMismatchError("Message not found in session organization scope")
            db.expunge(row)
            return row

    def list_messages(self, session_id: UUID, organization_id: UUID) -> tuple[MessageRow, ...]:
        """Read existing messages only after validating the session's tenant scope."""
        with self._session_factory() as db:
            if db.scalar(self._scoped_session_query(session_id, organization_id)) is None:
                raise OwnershipMismatchError("Session not found in organization scope")
            return tuple(
                db.scalars(
                    select(MessageRow)
                    .where(MessageRow.session_id == session_id)
                    .order_by(MessageRow.created_at, MessageRow.message_id)
                ).all()
            )

    def list_user_message_source_refs(self, session_id: UUID, organization_id: UUID):
        """Scoped source metadata for legacy hash verification; no message text is scanned."""
        with self._session_factory() as db:
            if db.scalar(self._scoped_session_query(session_id, organization_id)) is None:
                raise OwnershipMismatchError("Session not found in organization scope")
            return tuple(
                db.execute(
                    select(MessageRow.message_id, MessageRow.created_at)
                    .where(MessageRow.session_id == session_id, MessageRow.actor == "user")
                    .order_by(MessageRow.message_id)
                ).all()
            )

    def add_question_event(self, row: QuestionEventRow, organization_id: UUID) -> QuestionEventRow:
        with self._session_factory.begin() as db:
            scoped = db.scalar(
                self._scoped_session_query(row.session_id, organization_id).with_for_update()
            )
            if scoped is None:
                raise OwnershipMismatchError("Session not found in organization scope")
            revision = db.scalar(
                select(SpecificationRevisionRow.revision_id).where(
                    SpecificationRevisionRow.session_id == row.session_id,
                    SpecificationRevisionRow.revision_id == row.specification_revision_id,
                )
            )
            if revision is None:
                raise NotFoundError("Question event revision does not belong to the session")
            db.add(row)
        return row

    def create_prompt_revision(
        self,
        row: PromptRevisionRow,
        compiled: CompiledPrompt,
        organization_id: UUID,
        expected_revision_id: UUID,
    ) -> PromptRevisionRow:
        compiled = CompiledPrompt.model_validate(compiled)
        self._validate_prompt_row(row, compiled)
        with self._session_factory.begin() as db:
            session = db.scalar(
                self._scoped_session_query(row.session_id, organization_id).with_for_update()
            )
            if session is None:
                raise OwnershipMismatchError("Session not found in organization scope")
            if session.current_revision_id != expected_revision_id:
                raise StaleRevisionError("Current revision changed during prompt compilation")
            revision = db.scalar(
                select(SpecificationRevisionRow.revision_id).where(
                    SpecificationRevisionRow.session_id == row.session_id,
                    SpecificationRevisionRow.revision_id == row.specification_revision_id,
                )
            )
            if revision is None:
                raise OwnershipMismatchError(
                    "Specification revision does not belong to prompt session"
                )
            db.add(row)
        return row

    def get_prompt_revision(
        self,
        session_id: UUID,
        prompt_revision_id: UUID,
        organization_id: UUID,
    ) -> tuple[PromptRevisionRow, CompiledPrompt]:
        self.get_design_session(session_id, organization_id)
        with self._session_factory() as db:
            row = db.scalar(
                select(PromptRevisionRow).where(
                    PromptRevisionRow.session_id == session_id,
                    PromptRevisionRow.prompt_revision_id == prompt_revision_id,
                )
            )
            if row is None:
                raise NotFoundError("Prompt revision not found")
            compiled = self._compiled_prompt(row)
            db.expunge(row)
            return row, compiled

    def list_prompt_revisions(
        self, session_id: UUID, organization_id: UUID
    ) -> tuple[tuple[PromptRevisionRow, CompiledPrompt], ...]:
        self.get_design_session(session_id, organization_id)
        with self._session_factory() as db:
            rows = db.scalars(
                select(PromptRevisionRow)
                .where(PromptRevisionRow.session_id == session_id)
                .order_by(PromptRevisionRow.created_at, PromptRevisionRow.prompt_revision_id)
            ).all()
            result = tuple((row, self._compiled_prompt(row)) for row in rows)
            for row in rows:
                db.expunge(row)
            return result

    def create_enrichment_cycle(
        self,
        *,
        enrichment_cycle_id: UUID,
        session_id: UUID,
        organization_id: UUID,
        expected_revision_id: UUID,
        expected_previous_cycle_number: int,
        result: AnyPromptEnrichmentResult,
        created_at: datetime,
    ) -> EnrichmentCycleRecord:
        """Atomically pin one verified release and append one immutable enrichment cycle."""

        try:
            enrichment = _decode_enrichment_payload(result)
        except ValidationError as exc:
            raise EnrichmentIntegrityError("enrichment result is invalid") from exc
        if enrichment.enrichment_version == "2.0.0":
            raise EnrichmentIntegrityError("F04 cycles require an atomic typed plan commit")
        if enrichment.knowledge_validation_report_sha256 is None:
            raise EnrichmentIntegrityError(
                "persisted enrichment requires verified ACTIVE release provenance"
            )
        if enrichment.design_revision_id != str(expected_revision_id):
            raise StaleRevisionError(
                "enrichment result does not match the expected Product State revision"
            )
        if expected_previous_cycle_number < 0:
            raise ValueError("expected_previous_cycle_number must be non-negative")

        pin_identity = (
            enrichment.knowledge_package_id,
            enrichment.knowledge_artifact_version,
            enrichment.knowledge_runtime_sha256,
            enrichment.knowledge_validation_report_sha256,
        )
        cycle_number = expected_previous_cycle_number + 1
        try:
            with self._session_factory.begin() as db:
                session = db.scalar(
                    self._scoped_session_query(session_id, organization_id).with_for_update()
                )
                if session is None:
                    raise OwnershipMismatchError("Session not found in organization scope")
                if session.current_revision_id != expected_revision_id:
                    raise StaleRevisionError(
                        "Current Product State revision changed during enrichment"
                    )
                revision = db.scalar(
                    select(SpecificationRevisionRow.revision_id).where(
                        SpecificationRevisionRow.session_id == session_id,
                        SpecificationRevisionRow.revision_id == expected_revision_id,
                    )
                )
                if revision is None:
                    raise OwnershipMismatchError(
                        "Product State revision does not belong to enrichment session"
                    )

                stored_pin = (
                    session.knowledge_package_id,
                    session.knowledge_artifact_version,
                    session.knowledge_runtime_sha256,
                    session.knowledge_validation_report_sha256,
                )
                if all(value is None for value in stored_pin):
                    (
                        session.knowledge_package_id,
                        session.knowledge_artifact_version,
                        session.knowledge_runtime_sha256,
                        session.knowledge_validation_report_sha256,
                    ) = pin_identity
                    session.updated_at = created_at
                elif stored_pin != pin_identity:
                    raise KnowledgeReleasePinConflictError(
                        "session is already pinned to a different Knowledge release"
                    )

                latest_cycle = db.scalar(
                    select(func.max(EnrichmentCycleRow.cycle_number)).where(
                        EnrichmentCycleRow.session_id == session_id
                    )
                )
                if (latest_cycle or 0) != expected_previous_cycle_number:
                    raise EnrichmentCycleConflictError(
                        "enrichment cycle sequence changed before commit"
                    )

                row = EnrichmentCycleRow(
                    enrichment_cycle_id=enrichment_cycle_id,
                    session_id=session_id,
                    cycle_number=cycle_number,
                    specification_revision_id=expected_revision_id,
                    knowledge_package_id=pin_identity[0],
                    knowledge_artifact_version=pin_identity[1],
                    knowledge_runtime_sha256=pin_identity[2],
                    knowledge_validation_report_sha256=pin_identity[3],
                    enrichment_version=enrichment.enrichment_version,
                    result_payload=enrichment.model_dump(mode="json"),
                    content_hash=enrichment.content_hash,
                    created_at=created_at,
                )
                db.add(row)
        except IntegrityError as exc:
            raise EnrichmentCycleConflictError(
                "enrichment cycle identity or sequence already exists"
            ) from exc

        return EnrichmentCycleRecord(
            enrichment_cycle_id=enrichment_cycle_id,
            session_id=session_id,
            cycle_number=cycle_number,
            specification_revision_id=expected_revision_id,
            release_pin=KnowledgeReleasePinRecord(
                session_id=session_id,
                package_id=pin_identity[0],
                artifact_version=pin_identity[1],
                runtime_sha256=pin_identity[2],
                validation_report_sha256=pin_identity[3],
            ),
            result=enrichment,
            created_at=created_at,
        )

    def commit_initial_enrichment(
        self,
        *,
        enrichment_cycle_id: UUID,
        session_id: UUID,
        organization_id: UUID,
        expected_revision_id: UUID,
        resulting_revision: AnyDesignRevision | object | None,
        result: AnyPromptEnrichmentResult,
        created_at: datetime,
        clarification_plan_id: UUID | None = None,
        clarification_plan_payload: dict | None = None,
        release_binding: KnowledgeReleaseBinding | None = None,
        verify=None,
        first_turn_payload: dict | None = None,
    ) -> EnrichmentCycleRecord:
        """Stage the first edit/pin/cycle; optional read-only verification precedes commit."""

        try:
            enrichment = _decode_enrichment_payload(result)
            revision = (
                validate_design_revision(resulting_revision)
                if resulting_revision is not None
                else None
            )
        except ValidationError as exc:
            raise EnrichmentIntegrityError("initial enrichment result is invalid") from exc
        authoritative_revision_id = (
            revision.revision_id if revision is not None else expected_revision_id
        )
        if enrichment.knowledge_validation_report_sha256 is None:
            raise EnrichmentIntegrityError(
                "persisted enrichment requires verified ACTIVE release provenance"
            )
        if enrichment.design_revision_id != str(authoritative_revision_id):
            raise EnrichmentIntegrityError(
                "initial enrichment does not match the authoritative Product State revision"
            )
        if revision is not None and revision.parent_revision_id != expected_revision_id:
            raise EnrichmentIntegrityError(
                "initial enrichment revision does not continue the expected revision"
            )
        pin_identity = (
            enrichment.knowledge_package_id,
            enrichment.knowledge_artifact_version,
            enrichment.knowledge_runtime_sha256,
            enrichment.knowledge_validation_report_sha256,
        )
        if release_binding is not None:
            release_binding = KnowledgeReleaseBinding.model_validate(
                release_binding.model_dump(mode="json")
            )
            if (
                release_binding.knowledge_contract_version != "1.1.0"
                or release_binding.release_identity != pin_identity
            ):
                raise KnowledgeReleasePinConflictError("Initial Knowledge binding mismatch")
        plan_payload = self._prepare_clarification_plan(
            clarification_plan_id=clarification_plan_id,
            clarification_plan_payload=clarification_plan_payload,
            session_id=session_id,
            specification_revision_id=authoritative_revision_id,
            release_identity=pin_identity,
        )
        if enrichment.enrichment_version == "2.0.0" and plan_payload is None:
            raise EnrichmentIntegrityError("F04 initial enrichment requires an atomic Plan2")
        record = EnrichmentCycleRecord(
            enrichment_cycle_id=enrichment_cycle_id,
            source_contract="jewelai.st01.first-turn/1.0.0"
            if first_turn_payload is not None
            else None,
            session_id=session_id,
            cycle_number=1,
            specification_revision_id=authoritative_revision_id,
            release_pin=KnowledgeReleasePinRecord(
                session_id=session_id,
                package_id=pin_identity[0],
                artifact_version=pin_identity[1],
                runtime_sha256=pin_identity[2],
                validation_report_sha256=pin_identity[3],
                binding=release_binding,
            ),
            result=enrichment,
            created_at=created_at,
        )
        try:
            with self._session_factory.begin() as db:
                session = db.scalar(
                    self._scoped_session_query(session_id, organization_id).with_for_update()
                )
                if session is None:
                    raise OwnershipMismatchError("Session not found in organization scope")
                self._require_native_workflow(db, session_id)
                if session.current_revision_id != expected_revision_id:
                    raise StaleRevisionError(
                        "Current Product State revision changed before initial enrichment commit"
                    )
                if db.scalar(
                    select(func.count())
                    .select_from(EnrichmentCycleRow)
                    .where(EnrichmentCycleRow.session_id == session_id)
                ):
                    raise EnrichmentCycleConflictError(
                        "initial enrichment cycle already exists for the session"
                    )
                stored_pin = (
                    session.knowledge_package_id,
                    session.knowledge_artifact_version,
                    session.knowledge_runtime_sha256,
                    session.knowledge_validation_report_sha256,
                )
                if all(value is None for value in stored_pin):
                    (
                        session.knowledge_package_id,
                        session.knowledge_artifact_version,
                        session.knowledge_runtime_sha256,
                        session.knowledge_validation_report_sha256,
                    ) = pin_identity
                elif stored_pin != pin_identity:
                    raise KnowledgeReleasePinConflictError(
                        "session is already pinned to a different Knowledge release"
                    )
                parent = self._locked_revision(db, session_id, expected_revision_id)
                if revision is not None:
                    self._validate_next_revision(parent, revision)
                    db.add(self._revision_row(session_id, revision))
                    db.flush()
                    session.current_revision_id = revision.revision_id
                    session.updated_at = revision.created_at
                else:
                    session.updated_at = created_at
                row = EnrichmentCycleRow(
                    enrichment_cycle_id=enrichment_cycle_id,
                    source_contract="jewelai.st01.first-turn/1.0.0"
                    if first_turn_payload is not None
                    else None,
                    session_id=session_id,
                    cycle_number=1,
                    specification_revision_id=authoritative_revision_id,
                    knowledge_package_id=pin_identity[0],
                    knowledge_artifact_version=pin_identity[1],
                    knowledge_runtime_sha256=pin_identity[2],
                    knowledge_validation_report_sha256=pin_identity[3],
                    enrichment_version=enrichment.enrichment_version,
                    result_payload=enrichment.model_dump(mode="json"),
                    content_hash=enrichment.content_hash,
                    created_at=created_at,
                )
                db.add(row)
                db.flush()
                if release_binding is not None:
                    row.knowledge_contract_version = release_binding.knowledge_contract_version
                    db.add(
                        KnowledgeReleaseBindingRow(
                            session_id=session_id,
                            enrichment_cycle_id=enrichment_cycle_id,
                            cycle_number=1,
                            specification_revision_id=authoritative_revision_id,
                            organization_id=organization_id,
                            payload=release_binding.model_dump(mode="json"),
                            content_hash=release_binding.content_hash,
                        )
                    )
                    db.flush()
                if plan_payload is not None:
                    self._add_clarification_plan(
                        db,
                        clarification_plan_id=clarification_plan_id,
                        organization_id=organization_id,
                        session=session,
                        cycle=row,
                        payload=plan_payload,
                        created_at=created_at,
                    )
                    db.flush()
                if first_turn_payload is not None:
                    from .first_turns import stage_first_turn

                    stage_first_turn(
                        db, session, row, expected_revision_id, first_turn_payload, organization_id
                    )
                    db.flush()
                if verify is not None:
                    from .preparations import locked_reader

                    verify(locked_reader(db), record)
        except IntegrityError as exc:
            raise EnrichmentCycleConflictError(
                "initial revision or enrichment cycle already exists"
            ) from exc
        return record

    def get_first_conversation_turn(self, session_id, organization_id):
        from .first_turns import read_first_turn

        return read_first_turn(self, session_id, organization_id)

    def get_initial_conversation_turn(self, session_id, organization_id):
        from .initial_turns import read

        return read(self, session_id, organization_id)

    def commit_initial_conversation_turn(self, **kwargs):
        from .initial_turns import commit

        return commit(self, **kwargs)

    def commit_initial_conversation_reply(self, **kwargs):
        from .initial_turns import deliver

        return deliver(self, **kwargs)

    def get_knowledge_release_pin(
        self, session_id: UUID, organization_id: UUID
    ) -> KnowledgeReleasePinRecord:
        session = self.get_design_session(session_id, organization_id)
        return self._knowledge_release_pin(session)

    def restore_pinned_knowledge_runtime(
        self,
        session_id: UUID,
        organization_id: UUID,
        artifact_store: AnyKnowledgeStore,
        *,
        active_release: AnyActiveKnowledge | object,
        validation_report: AnyValidationReport | object,
    ) -> AnyActiveKnowledge:
        pin = self.get_knowledge_release_pin(session_id, organization_id)
        return pin.restore_verified_runtime(
            artifact_store,
            active_release=active_release,
            validation_report=validation_report,
        )

    @contextmanager
    def read_enrichment_history(self, session_id, organization_id):
        """One scoped frame, serialized with existing session-first command writers.

        Reuse the preparation reader so nested loads neither reopen nor close the
        transaction. This also works when the caller already holds its write lock.
        """
        from .preparations import locked_reader

        with self._session_factory() as db:
            row = db.scalar(
                self._scoped_session_query(session_id, organization_id).with_for_update(read=True)
            )
            if row is None:
                raise NotFoundError("Session not found")
            yield locked_reader(db)

    @staticmethod
    def _require_native_workflow(db, session_id):
        if db.get(InitialConversationTurnRow, session_id) is not None:
            raise UnsupportedWorkflowVersionError("US-01 first turn requires its versioned reader")
        if (
            db.scalar(
                select(EnrichmentCycleRow.enrichment_cycle_id)
                .where(
                    EnrichmentCycleRow.session_id == session_id,
                    EnrichmentCycleRow.enrichment_version == "3.0.0",
                )
                .limit(1)
            )
            is not None
        ):
            raise UnsupportedWorkflowVersionError("Explicit workflow3 is required")

    def require_native_workflow(self, session_id, organization_id):
        with self._session_factory() as db:
            if db.scalar(self._scoped_session_query(session_id, organization_id)) is None:
                raise NotFoundError("Session not found")
            self._require_native_workflow(db, session_id)

    def commit_continuation(
        self, session_id, organization_id, build, *, principal_id, created_at, verify
    ):
        """Session-first F05 unit of work over existing rows; builder uses locked reads.

        Source/replay/full-head verification occurs in the version-specific runtime
        under this lock. No publishing or network/provider work belongs here.
        """
        from jewelai_domain.preservation import contract_hash

        from .preparations import _authorize_and_lock, locked_reader

        with self._session_factory.begin() as db:
            session = _authorize_and_lock(self, db, organization_id, session_id, principal_id)
            draft = build(locked_reader(db))
            if draft.get("replayed"):
                return {**draft, "current_state": verify(locked_reader(db))}
            # Ordinary scoped readers detach their returned session row. The
            # verified builder uses those readers, so reacquire the already
            # locked identity before updating the current canonical pointer.
            session = db.get(DesignSessionRow, session_id)
            result = _decode_enrichment_payload(draft["cycle_result"])
            if result.enrichment_version != "3.0.0":
                raise EnrichmentIntegrityError("Continuation requires exact enrichment3")
            revision = draft.get("revision")
            if revision is not None:
                parent = self._locked_revision(db, session_id, session.current_revision_id)
                self._validate_next_revision(parent, revision)
                db.add(self._revision_row(session_id, revision))
                db.flush()
                session.current_revision_id = revision.revision_id
                session.updated_at = revision.created_at
            self._validate_f04_snapshot(db, session, result, session.current_revision_id)
            latest = db.scalar(
                select(EnrichmentCycleRow)
                .where(EnrichmentCycleRow.session_id == session_id)
                .order_by(EnrichmentCycleRow.cycle_number.desc())
                .limit(1)
            )
            if latest is None or draft["cycle_number"] != latest.cycle_number + 1:
                raise EnrichmentCycleConflictError("Continuation cycle sequence changed")
            payload = draft["plan_payload"]
            from jewelai_domain.clarification_state import evidence_bytes

            envelopes = (
                result,
                payload,
                *(
                    draft[k]
                    for k in ("answer_result", "correction_result")
                    if draft.get(k) is not None
                ),
            )
            if any(len(evidence_bytes(v)) > 1_048_576 for v in envelopes):
                raise EnrichmentIntegrityError("Continuation artifact exceeds capacity")
            core = payload["allocated_current_frame_core"]
            if (
                payload["plan_version"] != "3.0.0"
                or payload["content_hash"]
                != contract_hash(
                    "jewelai.ClarificationPlan/3.0.0",
                    {k: v for k, v in payload.items() if k != "content_hash"},
                )
                or payload["context"] != result.context.model_dump(mode="json")
                or core["plan_id"] != str(draft["plan_id"])
                or core["enrichment_cycle_id"] != str(draft["cycle_id"])
                or core["enrichment_cycle_number"] != draft["cycle_number"]
                or core["enrichment_result_hash"] != result.content_hash
                or core["revision_id"] != str(session.current_revision_id)
            ):
                raise ClarificationPlanIntegrityError("Continuation plan/cycle mismatch")
            cycle = EnrichmentCycleRow(
                enrichment_cycle_id=draft["cycle_id"],
                session_id=session_id,
                cycle_number=draft["cycle_number"],
                specification_revision_id=session.current_revision_id,
                knowledge_package_id=result.knowledge_package_id,
                knowledge_artifact_version=result.knowledge_artifact_version,
                knowledge_runtime_sha256=result.knowledge_runtime_sha256,
                knowledge_validation_report_sha256=result.knowledge_validation_report_sha256,
                enrichment_version="3.0.0",
                result_payload=result.model_dump(mode="json"),
                content_hash=result.content_hash,
                created_at=created_at,
            )
            db.add(cycle)
            db.flush()
            correction = draft.get("correction_result")
            if correction is not None:
                payload3 = correction.model_dump(mode="json")
                if (
                    correction.correction_version != "3.0.0"
                    or correction.context != result.context
                    or correction.next_enrichment_result != result
                    or correction.next_enrichment_cycle_id != cycle.enrichment_cycle_id
                    or correction.authoritative_revision.revision_id != session.current_revision_id
                    or correction.previous_head != draft["plan"].previous_head
                    or correction.source.message_id != str(correction.request.message_id)
                ):
                    raise UserCorrectionIntegrityError("Correction3 staging bindings mismatch")
                self._validate_release_identity(session, payload3)
                db.add(
                    UserCorrectionRow(
                        correction_record_id=draft["record_id"],
                        session_id=session_id,
                        source_kind=correction.source.kind,
                        source_message_id=correction.source.message_id,
                        source_identity_hash=self._canonical_hash(
                            dict(
                                kind=correction.source.kind, message_id=correction.source.message_id
                            )
                        ),
                        correction_text=correction.source_parse.original_text,
                        previous_revision_id=correction.previous_revision_id,
                        new_revision_id=correction.new_revision_id,
                        previous_enrichment_cycle_id=correction.previous_enrichment_cycle_id,
                        next_enrichment_cycle_id=cycle.enrichment_cycle_id,
                        outcome=correction.outcome.value,
                        reason=correction.reason.value
                        if hasattr(correction.reason, "value")
                        else correction.reason,
                        semantic_hash=correction.semantic_hash,
                        knowledge_package_id=correction.knowledge_package_id,
                        knowledge_artifact_version=correction.knowledge_artifact_version,
                        knowledge_runtime_sha256=correction.knowledge_runtime_sha256,
                        knowledge_validation_report_sha256=correction.knowledge_validation_report_sha256,
                        dictionary_artifact_version=correction.dictionary_artifact_version,
                        prompt_template_artifact_version=correction.prompt_template_artifact_version,
                        result_payload=payload3,
                        content_hash=correction.content_hash,
                        created_at=created_at,
                    )
                )
                db.flush()
            answer = draft.get("answer_result")
            if answer is not None:
                payload3 = answer.model_dump(mode="json")
                source_plan = db.get(ClarificationPlanRow, answer.clarification_plan_id)
                if (
                    answer.answer_version != "3.0.0"
                    or answer.context != result.context
                    or answer.next_enrichment_result != result
                    or answer.answer_id != draft["record_id"]
                    or source_plan is None
                    or source_plan.session_id != session_id
                    or source_plan.organization_id != organization_id
                    or source_plan.content_hash != answer.plan_content_hash
                    or answer.previous_head != draft["plan"].previous_head
                    or answer.new_revision_id is not None
                    and answer.new_revision_id != session.current_revision_id
                ):
                    raise ClarificationDecisionIntegrityError("Answer3 staging bindings mismatch")
                self._validate_release_identity(session, payload3)
                db.add(
                    ClarificationAnswerRow(
                        answer_record_id=answer.answer_id,
                        clarification_plan_id=answer.clarification_plan_id,
                        session_id=session_id,
                        plan_content_hash=answer.plan_content_hash,
                        clarification_id=answer.clarification_id,
                        previous_revision_id=answer.previous_revision_id,
                        new_revision_id=answer.new_revision_id,
                        decision=answer.decision.value,
                        outcome=answer.outcome.value,
                        answer_hash=answer.answer_hash,
                        knowledge_package_id=answer.knowledge_package_id,
                        knowledge_artifact_version=answer.knowledge_artifact_version,
                        knowledge_runtime_sha256=answer.knowledge_runtime_sha256,
                        knowledge_validation_report_sha256=answer.knowledge_validation_report_sha256,
                        question_artifact_version=answer.question_artifact_version,
                        rules_artifact_version=answer.rules_artifact_version,
                        result_payload=payload3,
                        content_hash=answer.content_hash,
                        created_at=created_at,
                    )
                )
                db.flush()
            db.add(
                ClarificationPlanRow(
                    clarification_plan_id=draft["plan_id"],
                    organization_id=organization_id,
                    session_id=session_id,
                    enrichment_cycle_id=cycle.enrichment_cycle_id,
                    specification_revision_id=session.current_revision_id,
                    plan_version="3.0.0",
                    knowledge_package_id=result.knowledge_package_id,
                    knowledge_artifact_version=result.knowledge_artifact_version,
                    knowledge_runtime_sha256=result.knowledge_runtime_sha256,
                    knowledge_validation_report_sha256=result.knowledge_validation_report_sha256,
                    dictionary_artifact_version=session.dictionary_artifact_version,
                    question_artifact_version=session.question_artifact_version,
                    rules_artifact_version=session.rules_artifact_version,
                    plan_payload=payload,
                    content_hash=payload["content_hash"],
                    created_at=created_at,
                )
            )
            db.flush()
            return {**draft, "current_state": verify(locked_reader(db))}

    def get_enrichment_cycle(
        self,
        session_id: UUID,
        enrichment_cycle_id: UUID,
        organization_id: UUID,
    ) -> EnrichmentCycleRecord:
        session = self.get_design_session(session_id, organization_id)
        pin = self._knowledge_release_pin(session)
        with self._session_factory() as db:
            row = db.scalar(
                select(EnrichmentCycleRow).where(
                    EnrichmentCycleRow.session_id == session_id,
                    EnrichmentCycleRow.enrichment_cycle_id == enrichment_cycle_id,
                )
            )
            if row is None:
                raise NotFoundError("Enrichment cycle not found")
            return self._enrichment_cycle_record(row, pin, db=db, session=session)

    def list_enrichment_cycles(
        self, session_id: UUID, organization_id: UUID
    ) -> tuple[EnrichmentCycleRecord, ...]:
        session = self.get_design_session(session_id, organization_id)
        pin = self._knowledge_release_pin(session)
        with self._session_factory() as db:
            rows = db.scalars(
                select(EnrichmentCycleRow)
                .where(EnrichmentCycleRow.session_id == session_id)
                .order_by(EnrichmentCycleRow.cycle_number)
            ).all()
            return tuple(
                self._enrichment_cycle_record(row, pin, db=db, session=session) for row in rows
            )

    def get_clarification_plan(
        self,
        session_id: UUID,
        clarification_plan_id: UUID,
        organization_id: UUID,
    ) -> ClarificationPlanRecord:
        with self._session_factory() as db:
            session = db.scalar(self._scoped_session_query(session_id, organization_id))
            if session is None:
                raise OwnershipMismatchError("Clarification plan not found in organization scope")
            row = db.scalar(
                select(ClarificationPlanRow).where(
                    ClarificationPlanRow.clarification_plan_id == clarification_plan_id,
                    ClarificationPlanRow.session_id == session_id,
                    ClarificationPlanRow.organization_id == organization_id,
                )
            )
            if row is None:
                raise NotFoundError("Clarification plan not found")
            return self._clarification_plan_record(db, row, session)

    def get_clarification_plan_for_cycle(
        self,
        session_id: UUID,
        enrichment_cycle_id: UUID,
        organization_id: UUID,
    ) -> ClarificationPlanRecord:
        with self._session_factory() as db:
            session = db.scalar(self._scoped_session_query(session_id, organization_id))
            if session is None:
                raise OwnershipMismatchError("Clarification plan not found in organization scope")
            row = db.scalar(
                select(ClarificationPlanRow).where(
                    ClarificationPlanRow.session_id == session_id,
                    ClarificationPlanRow.organization_id == organization_id,
                    ClarificationPlanRow.enrichment_cycle_id == enrichment_cycle_id,
                )
            )
            if row is None:
                raise NotFoundError("Clarification plan not found")
            return self._clarification_plan_record(db, row, session)

    def list_clarification_plans(
        self, session_id: UUID, organization_id: UUID
    ) -> tuple[ClarificationPlanRecord, ...]:
        with self._session_factory() as db:
            session = db.scalar(self._scoped_session_query(session_id, organization_id))
            if session is None:
                raise OwnershipMismatchError("Session not found in organization scope")
            rows = db.scalars(
                select(ClarificationPlanRow)
                .where(
                    ClarificationPlanRow.session_id == session_id,
                    ClarificationPlanRow.organization_id == organization_id,
                )
                .order_by(
                    ClarificationPlanRow.created_at,
                    ClarificationPlanRow.clarification_plan_id,
                )
            ).all()
            return tuple(self._clarification_plan_record(db, row, session) for row in rows)

    def commit_clarification_answer(
        self,
        *,
        answer_record_id: UUID,
        clarification_plan_id: UUID | None = None,
        session_id: UUID,
        organization_id: UUID,
        expected_revision_id: UUID,
        result_payload: dict,
        created_at: datetime,
        next_enrichment_cycle_id: UUID | None = None,
        next_enrichment_result: AnyPromptEnrichmentResult | None = None,
        next_clarification_plan_id: UUID | None = None,
        next_clarification_plan_payload: dict | None = None,
    ) -> ClarificationAnswerRecord:
        """Atomically record one validated answer and its optional revision transition."""

        payload = self._verified_payload_hash(
            result_payload,
            hash_field="content_hash",
            error_type=ClarificationDecisionIntegrityError,
        )
        try:
            payload_session_id = UUID(payload["session_id"])
            previous_revision_id = UUID(payload["previous_revision_id"])
            new_revision_id = (
                UUID(payload["new_revision_id"]) if payload["new_revision_id"] else None
            )
            resulting_revision = (
                validate_design_revision(payload["resulting_revision"])
                if payload["resulting_revision"] is not None
                else None
            )
        except (KeyError, TypeError, ValueError, ValidationError) as exc:
            raise ClarificationDecisionIntegrityError(
                "clarification answer result is invalid"
            ) from exc
        if (
            payload_session_id != session_id
            or previous_revision_id != expected_revision_id
            or (new_revision_id is None) != (resulting_revision is None)
            or (
                resulting_revision is not None
                and (
                    resulting_revision.revision_id != new_revision_id
                    or resulting_revision.parent_revision_id != previous_revision_id
                )
            )
        ):
            raise ClarificationDecisionIntegrityError(
                "clarification answer lineage does not match the commit request"
            )
        if (next_enrichment_cycle_id is None) != (next_enrichment_result is None):
            raise ClarificationDecisionIntegrityError(
                "clarification re-enrichment identity and result must be supplied together"
            )
        next_enrichment = None
        if next_enrichment_result is not None:
            try:
                next_enrichment = _decode_enrichment_payload(next_enrichment_result)
            except ValidationError as exc:
                raise ClarificationDecisionIntegrityError(
                    "clarification re-enrichment result is invalid"
                ) from exc
            authoritative_revision_id = new_revision_id or expected_revision_id
            if (
                next_enrichment.design_revision_id != str(authoritative_revision_id)
                or next_enrichment.knowledge_package_id != payload["knowledge_package_id"]
                or next_enrichment.knowledge_artifact_version
                != payload["knowledge_artifact_version"]
                or next_enrichment.knowledge_runtime_sha256 != payload["knowledge_runtime_sha256"]
                or next_enrichment.knowledge_validation_report_sha256
                != payload["knowledge_validation_report_sha256"]
            ):
                raise ClarificationDecisionIntegrityError(
                    "clarification re-enrichment lineage does not match the answer"
                )
        next_plan_payload = self._prepare_clarification_plan(
            clarification_plan_id=next_clarification_plan_id,
            clarification_plan_payload=next_clarification_plan_payload,
            session_id=session_id,
            specification_revision_id=new_revision_id or expected_revision_id,
            release_identity=(
                payload["knowledge_package_id"],
                payload["knowledge_artifact_version"],
                payload["knowledge_runtime_sha256"],
                payload["knowledge_validation_report_sha256"],
            ),
        )
        if payload.get("answer_version") == "2.0.0" and (
            next_plan_payload is None or next_enrichment is None
        ):
            raise ClarificationDecisionIntegrityError(
                "F04 answers require an atomic cycle and Plan2"
            )
        if next_plan_payload is not None and next_enrichment is None:
            raise ClarificationDecisionIntegrityError(
                "a clarification plan requires its enrichment cycle"
            )

        try:
            with self._session_factory.begin() as db:
                session = db.scalar(
                    self._scoped_session_query(session_id, organization_id).with_for_update()
                )
                if session is None:
                    raise OwnershipMismatchError("Session not found in organization scope")
                self._require_native_workflow(db, session_id)
                self._validate_release_identity(session, payload)
                if (
                    session.question_artifact_version != payload["question_artifact_version"]
                    or session.rules_artifact_version != payload["rules_artifact_version"]
                ):
                    raise ClarificationDecisionIntegrityError(
                        "clarification answer artifact lineage does not match the session"
                    )
                existing = db.scalar(
                    select(ClarificationAnswerRow).where(
                        ClarificationAnswerRow.session_id == session_id,
                        ClarificationAnswerRow.plan_content_hash == payload["plan_content_hash"],
                        ClarificationAnswerRow.clarification_id == payload["clarification_id"],
                    )
                )
                if existing is not None:
                    if existing.answer_hash != payload["answer_hash"]:
                        raise ClarificationDecisionConflictError(
                            "clarification question already has a different decision"
                        )
                    return self._clarification_answer_record(db, existing, session)
                if clarification_plan_id is not None:
                    plan = db.scalar(
                        select(ClarificationPlanRow).where(
                            ClarificationPlanRow.clarification_plan_id == clarification_plan_id,
                            ClarificationPlanRow.session_id == session_id,
                            ClarificationPlanRow.organization_id == organization_id,
                        )
                    )
                    if plan is None or plan.content_hash != payload["plan_content_hash"]:
                        raise ClarificationDecisionIntegrityError(
                            "clarification answer does not match its durable plan"
                        )
                if session.current_revision_id != expected_revision_id:
                    raise StaleRevisionError(
                        "Current Product State revision changed before answer commit"
                    )
                latest_cycle = None
                if next_enrichment is not None:
                    latest_cycle = db.scalar(
                        select(EnrichmentCycleRow)
                        .where(EnrichmentCycleRow.session_id == session_id)
                        .order_by(EnrichmentCycleRow.cycle_number.desc())
                        .limit(1)
                        .with_for_update()
                    )
                    if (
                        latest_cycle is None
                        or latest_cycle.specification_revision_id != expected_revision_id
                    ):
                        raise EnrichmentCycleConflictError(
                            "authoritative enrichment cycle changed before answer commit"
                        )
                    if payload.get("answer_version") == "2.0.0":
                        if (
                            clarification_plan_id is None
                            or plan.enrichment_cycle_id != latest_cycle.enrichment_cycle_id
                            or UUID(payload["source_plan_id"]) != plan.clarification_plan_id
                            or next_plan_payload is None
                            or next_plan_payload["trigger"]["previous_plan_id"]
                            != str(plan.clarification_plan_id)
                            or next_plan_payload["trigger"]["previous_plan_hash"]
                            != plan.content_hash
                        ):
                            raise EnrichmentCycleConflictError(
                                "F answer requires the exact current plan/cycle"
                            )
                parent = self._locked_revision(db, session_id, expected_revision_id)
                if payload.get("answer_version") == "2.0.0":
                    self._validate_f04_result_evidence(
                        db, session, payload, parent, resulting_revision
                    )
                if resulting_revision is not None:
                    self._validate_next_revision(parent, resulting_revision)
                    db.add(self._revision_row(session_id, resulting_revision))
                    db.flush()
                    session.current_revision_id = resulting_revision.revision_id
                    session.updated_at = resulting_revision.created_at
                    db.flush()
                if next_enrichment is not None:
                    next_cycle = EnrichmentCycleRow(
                        enrichment_cycle_id=next_enrichment_cycle_id,
                        session_id=session_id,
                        cycle_number=latest_cycle.cycle_number + 1,
                        specification_revision_id=new_revision_id or expected_revision_id,
                        knowledge_package_id=payload["knowledge_package_id"],
                        knowledge_artifact_version=payload["knowledge_artifact_version"],
                        knowledge_runtime_sha256=payload["knowledge_runtime_sha256"],
                        knowledge_validation_report_sha256=payload[
                            "knowledge_validation_report_sha256"
                        ],
                        enrichment_version=next_enrichment.enrichment_version,
                        result_payload=next_enrichment.model_dump(mode="json"),
                        content_hash=next_enrichment.content_hash,
                        created_at=created_at,
                    )
                    db.add(next_cycle)
                    db.flush()
                    if next_plan_payload is not None:
                        self._add_clarification_plan(
                            db,
                            clarification_plan_id=next_clarification_plan_id,
                            organization_id=organization_id,
                            session=session,
                            cycle=next_cycle,
                            payload=next_plan_payload,
                            created_at=created_at,
                        )
                        db.flush()
                row = ClarificationAnswerRow(
                    answer_record_id=answer_record_id,
                    clarification_plan_id=clarification_plan_id,
                    session_id=session_id,
                    plan_content_hash=payload["plan_content_hash"],
                    clarification_id=payload["clarification_id"],
                    previous_revision_id=previous_revision_id,
                    new_revision_id=new_revision_id,
                    decision=payload["decision"],
                    outcome=payload["outcome"],
                    answer_hash=payload["answer_hash"],
                    knowledge_package_id=payload["knowledge_package_id"],
                    knowledge_artifact_version=payload["knowledge_artifact_version"],
                    knowledge_runtime_sha256=payload["knowledge_runtime_sha256"],
                    knowledge_validation_report_sha256=payload[
                        "knowledge_validation_report_sha256"
                    ],
                    question_artifact_version=payload["question_artifact_version"],
                    rules_artifact_version=payload["rules_artifact_version"],
                    result_payload=payload,
                    content_hash=payload["content_hash"],
                    created_at=created_at,
                )
                db.add(row)
                db.flush()
                return self._clarification_answer_record(db, row, session)
        except IntegrityError as exc:
            raise ClarificationDecisionConflictError(
                "clarification answer or revision already exists"
            ) from exc

    def commit_clarification_resume(
        self,
        *,
        session_id,
        organization_id,
        request_payload,
        request_hash,
        cause_id,
        next_enrichment_cycle_id,
        next_enrichment_result,
        next_clarification_plan_id,
        next_clarification_plan_payload,
        created_at,
    ):
        """Append one F resume plan/cycle atomically; never manufacture an answer/edit."""
        enriched = _decode_enrichment_payload(next_enrichment_result)
        payload = self._prepare_clarification_plan(
            clarification_plan_id=next_clarification_plan_id,
            clarification_plan_payload=next_clarification_plan_payload,
            session_id=session_id,
            specification_revision_id=UUID(request_payload["expected_revision_id"]),
            release_identity=(
                enriched.knowledge_package_id,
                enriched.knowledge_artifact_version,
                enriched.knowledge_runtime_sha256,
                enriched.knowledge_validation_report_sha256,
            ),
        )
        try:
            with self._session_factory.begin() as db:
                session = db.scalar(
                    self._scoped_session_query(session_id, organization_id).with_for_update()
                )
                if session is None:
                    raise OwnershipMismatchError("Session not found in organization scope")
                self._require_native_workflow(db, session_id)
                self._validate_release_identity(session, payload)
                message = db.scalar(
                    select(MessageRow).where(
                        MessageRow.session_id == session_id,
                        MessageRow.message_id == UUID(request_payload["message_id"]),
                    )
                )
                if message is None or message.actor != "user":
                    raise OwnershipMismatchError("Resume Message not found in user session scope")
                existing = db.scalars(
                    select(ClarificationPlanRow).where(
                        ClarificationPlanRow.session_id == session_id,
                        ClarificationPlanRow.organization_id == organization_id,
                    )
                ).all()
                for row in existing:
                    trigger = row.plan_payload.get("trigger", {})
                    if (
                        trigger.get("kind") == "explicit_resume"
                        and trigger.get("request_id") == request_payload["request_id"]
                    ):
                        if trigger.get("request_hash") != request_hash:
                            raise ClarificationDecisionConflictError(
                                "Resume request already has a different intent"
                            )
                        return self._clarification_plan_record(db, row, session)
                if session.current_revision_id != UUID(request_payload["expected_revision_id"]):
                    raise StaleRevisionError("Product State changed before resume")
                latest = db.scalar(
                    select(EnrichmentCycleRow)
                    .where(EnrichmentCycleRow.session_id == session_id)
                    .order_by(EnrichmentCycleRow.cycle_number.desc())
                    .limit(1)
                    .with_for_update()
                )
                if (
                    latest is None
                    or latest.enrichment_cycle_id
                    != UUID(request_payload["expected_enrichment_cycle_id"])
                    or latest.content_hash != request_payload["expected_enrichment_result_hash"]
                ):
                    raise EnrichmentCycleConflictError("Resume enrichment frame changed")
                previous = db.scalar(
                    select(ClarificationPlanRow).where(
                        ClarificationPlanRow.enrichment_cycle_id == latest.enrichment_cycle_id,
                        ClarificationPlanRow.session_id == session_id,
                    )
                )
                if (
                    previous is None
                    or previous.content_hash != request_payload["expected_clarification_plan_hash"]
                ):
                    raise ClarificationDecisionConflictError("Resume clarification frame changed")
                self._clarification_plan_record(db, previous, session)
                old_states = {
                    s["cause_id"]: s for s in previous.plan_payload["frontier_core"]["cause_states"]
                }
                old = old_states.get(cause_id)
                trigger = payload["trigger"]
                if (
                    old is None
                    or (old["status"], old["offer_state"]) != ("OPEN", "DORMANT")
                    or trigger["kind"] != "explicit_resume"
                    or trigger["cause_id"] != cause_id
                    or trigger["request_id"] != request_payload["request_id"]
                    or trigger["request_hash"] != request_hash
                    or trigger["previous_plan_id"] != str(previous.clarification_plan_id)
                    or trigger["previous_plan_hash"] != previous.content_hash
                    or payload["cause_definitions"] != previous.plan_payload["cause_definitions"]
                    or enriched.content_hash != latest.content_hash
                ):
                    raise ClarificationDecisionConflictError(
                        "Cause is not eligible for this explicit resume"
                    )
                new_states = {s["cause_id"]: s for s in payload["frontier_core"]["cause_states"]}
                if set(new_states) != set(old_states) or any(
                    new_states[k]
                    != {**s, **({"offer_state": "AVAILABLE"} if k == cause_id else {})}
                    for k, s in old_states.items()
                ):
                    raise ClarificationDecisionConflictError("Resume cannot change causal history")
                row = EnrichmentCycleRow(
                    enrichment_cycle_id=next_enrichment_cycle_id,
                    session_id=session_id,
                    cycle_number=latest.cycle_number + 1,
                    specification_revision_id=session.current_revision_id,
                    knowledge_package_id=enriched.knowledge_package_id,
                    knowledge_artifact_version=enriched.knowledge_artifact_version,
                    knowledge_runtime_sha256=enriched.knowledge_runtime_sha256,
                    knowledge_validation_report_sha256=enriched.knowledge_validation_report_sha256,
                    enrichment_version="2.0.0",
                    result_payload=enriched.model_dump(mode="json"),
                    content_hash=enriched.content_hash,
                    created_at=created_at,
                )
                db.add(row)
                db.flush()
                self._add_clarification_plan(
                    db,
                    clarification_plan_id=next_clarification_plan_id,
                    organization_id=organization_id,
                    session=session,
                    cycle=row,
                    payload=payload,
                    created_at=created_at,
                )
                db.flush()
                stored = db.get(ClarificationPlanRow, next_clarification_plan_id)
                return self._clarification_plan_record(db, stored, session)
        except IntegrityError as exc:
            raise ClarificationDecisionConflictError(
                "Concurrent resume changed the current cycle"
            ) from exc

    def get_clarification_answer(
        self,
        session_id: UUID,
        plan_content_hash: str,
        clarification_id: str,
        organization_id: UUID,
    ) -> ClarificationAnswerRecord:
        with self._session_factory() as db:
            result = db.execute(
                select(DesignSessionRow, ClarificationAnswerRow)
                .join(ProjectRow, ProjectRow.project_id == DesignSessionRow.project_id)
                .join(
                    ClarificationAnswerRow,
                    ClarificationAnswerRow.session_id == DesignSessionRow.session_id,
                )
                .where(
                    DesignSessionRow.session_id == session_id,
                    ProjectRow.organization_id == organization_id,
                    ClarificationAnswerRow.plan_content_hash == plan_content_hash,
                    ClarificationAnswerRow.clarification_id == clarification_id,
                )
            ).one_or_none()
            if result is None:
                if db.scalar(self._scoped_session_query(session_id, organization_id)) is None:
                    raise OwnershipMismatchError("Session not found in organization scope")
                raise NotFoundError("Clarification answer not found")
            session, row = result
            return self._clarification_answer_record(db, row, session)

    def list_clarification_answers(
        self, session_id: UUID, organization_id: UUID
    ) -> tuple[ClarificationAnswerRecord, ...]:
        with self._session_factory() as db:
            results = db.execute(
                select(DesignSessionRow, ClarificationAnswerRow)
                .join(ProjectRow, ProjectRow.project_id == DesignSessionRow.project_id)
                .outerjoin(
                    ClarificationAnswerRow,
                    ClarificationAnswerRow.session_id == DesignSessionRow.session_id,
                )
                .where(
                    DesignSessionRow.session_id == session_id,
                    ProjectRow.organization_id == organization_id,
                )
                .order_by(
                    ClarificationAnswerRow.created_at, ClarificationAnswerRow.answer_record_id
                )
            ).all()
            if not results:
                raise OwnershipMismatchError("Session not found in organization scope")
            session = results[0][0]
            return tuple(
                self._clarification_answer_record(db, row, session)
                for _, row in results
                if row is not None
            )

    def commit_user_correction(
        self,
        *,
        correction_record_id: UUID,
        next_enrichment_cycle_id: UUID,
        session_id: UUID,
        organization_id: UUID,
        expected_revision_id: UUID,
        result_payload: dict,
        created_at: datetime,
        next_clarification_plan_id: UUID | None = None,
        next_clarification_plan_payload: dict | None = None,
        verify=None,
    ) -> UserCorrectionRecord:
        """Stage a correction/revision/cycle and verify the result before atomic commit."""

        payload = self._verified_payload_hash(
            result_payload,
            hash_field="content_hash",
            error_type=UserCorrectionIntegrityError,
        )
        try:
            payload_session_id = UUID(payload["session_id"])
            previous_revision_id = UUID(payload["previous_revision_id"])
            new_revision_id = (
                UUID(payload["new_revision_id"]) if payload["new_revision_id"] else None
            )
            authoritative_revision = validate_design_revision(payload["authoritative_revision"])
            next_enrichment = _decode_enrichment_payload(payload["next_enrichment_result"])
            source = payload["source"]
            previous_cycle_id = UUID(payload["previous_enrichment_cycle_id"])
        except (KeyError, TypeError, ValueError, ValidationError) as exc:
            raise UserCorrectionIntegrityError("correction result is invalid") from exc
        expected_authoritative_id = new_revision_id or previous_revision_id
        if (
            payload_session_id != session_id
            or previous_revision_id != expected_revision_id
            or authoritative_revision.revision_id != expected_authoritative_id
            or (
                new_revision_id is not None
                and authoritative_revision.parent_revision_id != previous_revision_id
            )
            or next_enrichment.design_revision_id != str(expected_authoritative_id)
        ):
            raise UserCorrectionIntegrityError(
                "correction lineage does not match the commit request"
            )
        next_plan_payload = self._prepare_clarification_plan(
            clarification_plan_id=next_clarification_plan_id,
            clarification_plan_payload=next_clarification_plan_payload,
            session_id=session_id,
            specification_revision_id=expected_authoritative_id,
            release_identity=(
                payload["knowledge_package_id"],
                payload["knowledge_artifact_version"],
                payload["knowledge_runtime_sha256"],
                payload["knowledge_validation_report_sha256"],
            ),
        )
        if payload.get("correction_version") == "2.0.0" and next_plan_payload is None:
            raise UserCorrectionIntegrityError("F04 corrections require an atomic cycle and Plan2")
        try:
            source_identity_hash = self._canonical_hash(
                {"kind": source["kind"], "message_id": source["message_id"]}
            )
        except (KeyError, TypeError) as exc:
            raise UserCorrectionIntegrityError("correction source identity is invalid") from exc

        try:
            with self._session_factory.begin() as db:
                session = db.scalar(
                    self._scoped_session_query(session_id, organization_id).with_for_update()
                )
                if session is None:
                    raise OwnershipMismatchError("Session not found in organization scope")
                self._require_native_workflow(db, session_id)
                self._validate_release_identity(session, payload)
                if (
                    session.dictionary_artifact_version != payload["dictionary_artifact_version"]
                    or session.prompt_artifact_version
                    != payload["prompt_template_artifact_version"]
                ):
                    raise UserCorrectionIntegrityError(
                        "correction artifact lineage does not match the session"
                    )
                existing = db.scalar(
                    select(UserCorrectionRow).where(
                        UserCorrectionRow.session_id == session_id,
                        UserCorrectionRow.source_identity_hash == source_identity_hash,
                    )
                )
                if existing is not None:
                    if payload.get("correction_version") == "2.0.0":
                        raise UserCorrectionConflictError(
                            "F correction source already has a durable result"
                        )
                    if existing.semantic_hash != payload["semantic_hash"]:
                        raise UserCorrectionConflictError(
                            "correction source already has a different result"
                        )
                    record = self._user_correction_record(db, existing, session)
                    if verify is not None:
                        from .preparations import locked_reader

                        verify(locked_reader(db), record)
                    return record
                if session.current_revision_id != expected_revision_id:
                    raise StaleRevisionError(
                        "Current Product State revision changed before correction commit"
                    )
                latest_cycle = db.scalar(
                    select(EnrichmentCycleRow)
                    .where(EnrichmentCycleRow.session_id == session_id)
                    .order_by(EnrichmentCycleRow.cycle_number.desc())
                    .limit(1)
                    .with_for_update()
                )
                if (
                    latest_cycle is None
                    or latest_cycle.enrichment_cycle_id != previous_cycle_id
                    or latest_cycle.cycle_number != payload["previous_enrichment_cycle_number"]
                    or latest_cycle.content_hash != payload["previous_enrichment_content_hash"]
                    or payload["next_enrichment_cycle_number"] != latest_cycle.cycle_number + 1
                ):
                    raise EnrichmentCycleConflictError(
                        "authoritative enrichment cycle changed before correction commit"
                    )
                self._validate_prior_answer_lineage(
                    db,
                    session,
                    latest_cycle,
                    payload.get("prior_answer_results"),
                    expected_revision_id,
                )
                parent = self._locked_revision(db, session_id, expected_revision_id)
                if payload.get("correction_version") == "2.0.0":
                    source_plan = db.scalar(
                        select(ClarificationPlanRow).where(
                            ClarificationPlanRow.enrichment_cycle_id
                            == latest_cycle.enrichment_cycle_id,
                            ClarificationPlanRow.session_id == session_id,
                        )
                    )
                    if (
                        source_plan is None
                        or next_plan_payload is None
                        or next_plan_payload["trigger"]["previous_plan_id"]
                        != str(source_plan.clarification_plan_id)
                        or next_plan_payload["trigger"]["previous_plan_hash"]
                        != source_plan.content_hash
                    ):
                        raise EnrichmentCycleConflictError(
                            "F correction requires exact current plan/cycle"
                        )
                    self._validate_f04_result_evidence(
                        db,
                        session,
                        payload,
                        parent,
                        authoritative_revision if new_revision_id else None,
                    )
                if new_revision_id is not None:
                    self._validate_next_revision(parent, authoritative_revision)
                    db.add(self._revision_row(session_id, authoritative_revision))
                    db.flush()
                    session.current_revision_id = new_revision_id
                    session.updated_at = authoritative_revision.created_at
                    db.flush()
                next_cycle = EnrichmentCycleRow(
                    enrichment_cycle_id=next_enrichment_cycle_id,
                    session_id=session_id,
                    cycle_number=payload["next_enrichment_cycle_number"],
                    specification_revision_id=expected_authoritative_id,
                    knowledge_package_id=payload["knowledge_package_id"],
                    knowledge_artifact_version=payload["knowledge_artifact_version"],
                    knowledge_runtime_sha256=payload["knowledge_runtime_sha256"],
                    knowledge_validation_report_sha256=payload[
                        "knowledge_validation_report_sha256"
                    ],
                    enrichment_version=next_enrichment.enrichment_version,
                    result_payload=next_enrichment.model_dump(mode="json"),
                    content_hash=next_enrichment.content_hash,
                    created_at=created_at,
                )
                db.add(next_cycle)
                db.flush()
                if next_plan_payload is not None:
                    self._add_clarification_plan(
                        db,
                        clarification_plan_id=next_clarification_plan_id,
                        organization_id=organization_id,
                        session=session,
                        cycle=next_cycle,
                        payload=next_plan_payload,
                        created_at=created_at,
                    )
                    db.flush()
                row = UserCorrectionRow(
                    correction_record_id=correction_record_id,
                    session_id=session_id,
                    source_kind=source["kind"],
                    source_message_id=source["message_id"],
                    source_identity_hash=source_identity_hash,
                    correction_text=payload["correction_text"],
                    previous_revision_id=previous_revision_id,
                    new_revision_id=new_revision_id,
                    previous_enrichment_cycle_id=previous_cycle_id,
                    next_enrichment_cycle_id=next_enrichment_cycle_id,
                    outcome=payload["outcome"],
                    reason=payload["reason"],
                    semantic_hash=payload["semantic_hash"],
                    knowledge_package_id=payload["knowledge_package_id"],
                    knowledge_artifact_version=payload["knowledge_artifact_version"],
                    knowledge_runtime_sha256=payload["knowledge_runtime_sha256"],
                    knowledge_validation_report_sha256=payload[
                        "knowledge_validation_report_sha256"
                    ],
                    dictionary_artifact_version=payload["dictionary_artifact_version"],
                    prompt_template_artifact_version=payload["prompt_template_artifact_version"],
                    result_payload=payload,
                    content_hash=payload["content_hash"],
                    created_at=created_at,
                )
                db.add(row)
                db.flush()
                record = self._user_correction_record(db, row, session)
                if verify is not None:
                    from .preparations import locked_reader

                    verify(locked_reader(db), record)
                return record
        except IntegrityError as exc:
            raise UserCorrectionConflictError(
                "correction, revision, or enrichment cycle already exists"
            ) from exc

    def get_user_correction(
        self,
        session_id: UUID,
        correction_record_id: UUID,
        organization_id: UUID,
    ) -> UserCorrectionRecord:
        with self._session_factory() as db:
            session = db.scalar(self._scoped_session_query(session_id, organization_id))
            if session is None:
                raise OwnershipMismatchError("Session not found in organization scope")
            row = db.scalar(
                select(UserCorrectionRow).where(
                    UserCorrectionRow.session_id == session_id,
                    UserCorrectionRow.correction_record_id == correction_record_id,
                )
            )
            if row is None:
                raise NotFoundError("User correction not found")
            return self._user_correction_record(db, row, session)

    def list_user_corrections(
        self, session_id: UUID, organization_id: UUID
    ) -> tuple[UserCorrectionRecord, ...]:
        with self._session_factory() as db:
            session = db.scalar(self._scoped_session_query(session_id, organization_id))
            if session is None:
                raise OwnershipMismatchError("Session not found in organization scope")
            rows = db.scalars(
                select(UserCorrectionRow)
                .where(UserCorrectionRow.session_id == session_id)
                .order_by(UserCorrectionRow.created_at, UserCorrectionRow.correction_record_id)
            ).all()
            return tuple(self._user_correction_record(db, row, session) for row in rows)

    def create_reference_binding(
        self,
        binding: ReferenceBinding | object,
        *,
        session_id: UUID,
        organization_id: UUID,
        created_at: datetime,
    ) -> ReferenceBinding:
        binding = ReferenceBinding.model_validate(binding)
        payload = binding.model_dump(mode="json")
        content_hash = self._canonical_hash(payload)
        try:
            asset_id = UUID(binding.asset_id)
        except ValueError as exc:
            raise ReferenceBindingIntegrityError(
                "reference binding asset_id must be a UUID"
            ) from exc
        try:
            with self._session_factory.begin() as db:
                session = db.scalar(
                    self._scoped_session_query(session_id, organization_id).with_for_update()
                )
                asset = db.scalar(
                    select(AssetRow).where(
                        AssetRow.asset_id == asset_id,
                        AssetRow.session_id == session_id,
                        AssetRow.organization_id == organization_id,
                        AssetRow.kind == AssetKind.REFERENCE.value,
                    )
                )
                if session is None or asset is None:
                    raise OwnershipMismatchError(
                        "Reference binding asset is outside session organization scope"
                    )
                existing = db.get(ReferenceBindingRow, binding.binding_id)
                if existing is not None:
                    if (
                        existing.session_id == session_id
                        and existing.organization_id == organization_id
                        and existing.content_hash == content_hash
                    ):
                        return self._reference_binding(existing)
                    raise ReferenceBindingConflictError(
                        "reference binding ID already exists with different content or scope"
                    )
                db.add(
                    ReferenceBindingRow(
                        binding_id=binding.binding_id,
                        organization_id=organization_id,
                        session_id=session_id,
                        asset_id=asset_id,
                        contract_version=binding.contract_version,
                        payload=payload,
                        content_hash=content_hash,
                        created_at=created_at,
                    )
                )
        except IntegrityError as exc:
            raise ReferenceBindingConflictError(
                "reference binding identity already exists"
            ) from exc
        return binding

    def get_reference_binding(
        self,
        session_id: UUID,
        binding_id: str,
        organization_id: UUID,
    ) -> ReferenceBinding:
        with self._session_factory() as db:
            row = db.scalar(
                select(ReferenceBindingRow).where(
                    ReferenceBindingRow.binding_id == binding_id,
                    ReferenceBindingRow.session_id == session_id,
                    ReferenceBindingRow.organization_id == organization_id,
                )
            )
            if row is None:
                raise OwnershipMismatchError(
                    "Reference binding not found in session organization scope"
                )
            return self._reference_binding(row)

    def list_reference_bindings(
        self, session_id: UUID, organization_id: UUID
    ) -> tuple[ReferenceBinding, ...]:
        self.get_design_session(session_id, organization_id)
        with self._session_factory() as db:
            rows = db.scalars(
                select(ReferenceBindingRow)
                .where(
                    ReferenceBindingRow.session_id == session_id,
                    ReferenceBindingRow.organization_id == organization_id,
                )
                .order_by(ReferenceBindingRow.created_at, ReferenceBindingRow.binding_id)
            ).all()
            return tuple(self._reference_binding(row) for row in rows)

    def create_visualization_verification(
        self,
        result: VisualizationVerificationResult | object,
        *,
        session_id: UUID,
        organization_id: UUID,
        created_at: datetime,
    ) -> VisualizationVerificationResult:
        result = VisualizationVerificationResult.model_validate(result)
        payload = result.model_dump(mode="json")
        content_hash = self._canonical_hash(payload)
        try:
            run_id = UUID(result.subject.generation_run_id)
            asset_id = UUID(result.subject.asset_id) if result.subject.asset_id else None
            revision_id = (
                UUID(result.subject.design_revision_id)
                if result.subject.design_revision_id
                else None
            )
            previous_asset_id = (
                UUID(result.subject.previous_asset_id) if result.subject.previous_asset_id else None
            )
        except ValueError as exc:
            raise VisualizationVerificationIntegrityError(
                "verification lineage IDs must be UUIDs"
            ) from exc
        try:
            with self._session_factory.begin() as db:
                session = db.scalar(
                    self._scoped_session_query(session_id, organization_id).with_for_update()
                )
                run = db.scalar(
                    select(GenerationRunRow).where(
                        GenerationRunRow.generation_run_id == run_id,
                        GenerationRunRow.session_id == session_id,
                    )
                )
                if session is None or run is None:
                    raise OwnershipMismatchError(
                        "Verification generation run is outside session organization scope"
                    )
                for candidate, label in (
                    (asset_id, "asset"),
                    (previous_asset_id, "previous asset"),
                ):
                    if candidate is not None:
                        asset = db.scalar(
                            select(AssetRow.asset_id).where(
                                AssetRow.asset_id == candidate,
                                AssetRow.session_id == session_id,
                                AssetRow.organization_id == organization_id,
                            )
                        )
                        if asset is None:
                            raise OwnershipMismatchError(
                                f"Verification {label} is outside session organization scope"
                            )
                if revision_id is not None:
                    revision = db.scalar(
                        select(SpecificationRevisionRow.revision_id).where(
                            SpecificationRevisionRow.revision_id == revision_id,
                            SpecificationRevisionRow.session_id == session_id,
                        )
                    )
                    if revision is None:
                        raise OwnershipMismatchError(
                            "Verification design revision is outside session scope"
                        )
                existing = db.get(VisualizationVerificationRow, result.verification_id)
                if existing is not None:
                    if (
                        existing.session_id == session_id
                        and existing.organization_id == organization_id
                        and existing.content_hash == content_hash
                    ):
                        return self._visualization_verification(existing)
                    raise VisualizationVerificationConflictError(
                        "verification ID already exists with different content or scope"
                    )
                db.add(
                    VisualizationVerificationRow(
                        verification_id=result.verification_id,
                        organization_id=organization_id,
                        session_id=session_id,
                        generation_run_id=run_id,
                        asset_id=asset_id,
                        design_revision_id=revision_id,
                        previous_asset_id=previous_asset_id,
                        contract_version=result.contract_version,
                        payload=payload,
                        content_hash=content_hash,
                        created_at=created_at,
                    )
                )
        except IntegrityError as exc:
            raise VisualizationVerificationConflictError(
                "verification identity already exists"
            ) from exc
        return result

    def get_visualization_verification(
        self,
        session_id: UUID,
        verification_id: str,
        organization_id: UUID,
    ) -> VisualizationVerificationResult:
        with self._session_factory() as db:
            row = db.scalar(
                select(VisualizationVerificationRow).where(
                    VisualizationVerificationRow.verification_id == verification_id,
                    VisualizationVerificationRow.session_id == session_id,
                    VisualizationVerificationRow.organization_id == organization_id,
                )
            )
            if row is None:
                raise OwnershipMismatchError("Verification not found in session organization scope")
            return self._visualization_verification(row)

    def list_visualization_verifications(
        self, session_id: UUID, organization_id: UUID
    ) -> tuple[VisualizationVerificationResult, ...]:
        self.get_design_session(session_id, organization_id)
        with self._session_factory() as db:
            rows = db.scalars(
                select(VisualizationVerificationRow)
                .where(
                    VisualizationVerificationRow.session_id == session_id,
                    VisualizationVerificationRow.organization_id == organization_id,
                )
                .order_by(
                    VisualizationVerificationRow.created_at,
                    VisualizationVerificationRow.verification_id,
                )
            ).all()
            return tuple(self._visualization_verification(row) for row in rows)

    def create_generation_run(self, run: GenerationRun, organization_id: UUID) -> GenerationRun:
        run = GenerationRun.model_validate(run)
        with self._session_factory.begin() as db:
            self._add_generation_run(db, run, organization_id)
        return run

    def create_generation_run_with_dispatch(
        self, run: GenerationRun, organization_id: UUID
    ) -> PendingGenerationDispatch:
        """Atomically persist an initial run and its one durable dispatch intent."""
        run = GenerationRun.model_validate(run)
        with self._session_factory.begin() as db:
            session, _ = self._add_generation_run(db, run, organization_id)
            db.flush()
            db.add(
                GenerationDispatchOutboxRow(
                    generation_run_id=run.generation_run_id,
                    created_at=run.created_at,
                    published_at=None,
                )
            )
            task = GenerationTaskEnvelope(
                generation_run_id=run.generation_run_id,
                session_id=session.session_id,
                organization_id=organization_id,
            )
        return PendingGenerationDispatch(task=task, created_at=run.created_at)

    def create_visualization_iteration_with_dispatches(
        self,
        *,
        iteration_id: UUID,
        session_id: UUID,
        prompt_revision_id: UUID,
        prompt_content_hash: str,
        runs: tuple[GenerationRun, ...],
        organization_id: UUID,
        created_at: datetime,
        iterative_edit_id: UUID | None = None,
    ) -> tuple[PendingGenerationDispatch, ...]:
        if not runs:
            raise ValueError("A visualization iteration requires at least one generation run")
        if any(
            run.session_id != session_id
            or run.prompt_revision_id != prompt_revision_id
            or run.prompt_content_hash != prompt_content_hash
            for run in runs
        ):
            raise ValueError("Iteration runs must share the exact session and prompt")
        with self._session_factory.begin() as db:
            scoped = db.scalar(
                self._scoped_session_query(session_id, organization_id).with_for_update()
            )
            prompt = db.scalar(
                select(PromptRevisionRow).where(
                    PromptRevisionRow.prompt_revision_id == prompt_revision_id,
                    PromptRevisionRow.session_id == session_id,
                )
            )
            if scoped is None or prompt is None or prompt.content_hash != prompt_content_hash:
                raise OwnershipMismatchError("Prompt revision does not belong to iteration scope")
            if iterative_edit_id is not None:
                edit = db.scalar(
                    select(IterativeEditRow).where(
                        IterativeEditRow.edit_id == iterative_edit_id,
                        IterativeEditRow.session_id == session_id,
                    )
                )
                existing_iteration = db.scalar(
                    select(VisualizationIterationRow.iteration_id).where(
                        VisualizationIterationRow.iterative_edit_id == iterative_edit_id
                    )
                )
                if edit is None:
                    raise OwnershipMismatchError("Iterative edit does not belong to session")
                if existing_iteration is not None:
                    raise VisualizationSelectionConflictError(
                        "Iterative edit already has a visualization iteration"
                    )
            db.add(
                VisualizationIterationRow(
                    iteration_id=iteration_id,
                    iterative_edit_id=iterative_edit_id,
                    session_id=session_id,
                    prompt_revision_id=prompt_revision_id,
                    prompt_content_hash=prompt_content_hash,
                    created_at=created_at,
                )
            )
            dispatches = []
            for run in runs:
                _, row = self._add_generation_run(db, run, organization_id)
                row.iteration_id = iteration_id

            # PostgreSQL may order inserts for independent mapped tables before
            # their application-level creation order. Materialize the iteration
            # and all referenced runs before adding their outbox rows so the
            # dispatch foreign keys are valid while retaining one transaction.
            db.flush()

            for run in runs:
                db.add(
                    GenerationDispatchOutboxRow(
                        generation_run_id=run.generation_run_id,
                        created_at=created_at,
                        published_at=None,
                    )
                )
                dispatches.append(
                    PendingGenerationDispatch(
                        task=GenerationTaskEnvelope(
                            generation_run_id=run.generation_run_id,
                            session_id=session_id,
                            organization_id=organization_id,
                        ),
                        created_at=created_at,
                    )
                )
        return tuple(dispatches)

    def get_visualization_iteration(
        self, session_id: UUID, iteration_id: UUID, organization_id: UUID
    ) -> VisualizationIterationRecord:
        self.get_design_session(session_id, organization_id)
        with self._session_factory() as db:
            iteration = db.scalar(
                select(VisualizationIterationRow).where(
                    VisualizationIterationRow.iteration_id == iteration_id,
                    VisualizationIterationRow.session_id == session_id,
                )
            )
            if iteration is None:
                raise NotFoundError("Visualization iteration not found")
            run_rows = db.scalars(
                select(GenerationRunRow)
                .where(GenerationRunRow.iteration_id == iteration_id)
                .order_by(GenerationRunRow.provider, GenerationRunRow.generation_run_id)
            ).all()
            asset_rows = db.scalars(
                select(AssetRow)
                .join(
                    GenerationRunRow,
                    GenerationRunRow.generation_run_id == AssetRow.generation_run_id,
                )
                .where(
                    GenerationRunRow.iteration_id == iteration_id,
                    AssetRow.session_id == session_id,
                )
                .order_by(GenerationRunRow.provider, AssetRow.asset_id)
            ).all()
            selection = db.get(VisualizationSelectionRow, iteration_id)
            edit = (
                db.get(IterativeEditRow, iteration.iterative_edit_id)
                if iteration.iterative_edit_id is not None
                else None
            )
            return VisualizationIterationRecord(
                iteration_id=iteration.iteration_id,
                session_id=iteration.session_id,
                prompt_revision_id=iteration.prompt_revision_id,
                prompt_content_hash=iteration.prompt_content_hash,
                created_at=self._utc(iteration.created_at),
                runs=tuple(self._generation_run(row) for row in run_rows),
                assets=tuple(self._asset(row) for row in asset_rows),
                decision=selection.decision if selection else None,
                selected_asset_id=selection.asset_id if selection else None,
                selected_by_principal_id=selection.selected_by_principal_id if selection else None,
                selected_at=self._utc(selection.created_at) if selection else None,
                iterative_edit_id=iteration.iterative_edit_id,
                source_asset_id=edit.source_asset_id if edit else None,
                starting_revision_id=edit.starting_revision_id if edit else None,
                change_message_id=edit.initial_message_id if edit else None,
            )

    def create_iterative_edit(
        self,
        *,
        edit_id: UUID,
        session_id: UUID,
        organization_id: UUID,
        starting_revision_id: UUID,
        initial_message_id: UUID,
        created_at: datetime,
    ) -> IterativeEditRecord:
        with self._session_factory.begin() as db:
            session = db.scalar(
                self._scoped_session_query(session_id, organization_id).with_for_update()
            )
            if session is None or session.current_revision_id != starting_revision_id:
                raise StaleRevisionError("Current revision changed before iterative edit")
            message = db.scalar(
                select(MessageRow).where(
                    MessageRow.message_id == initial_message_id,
                    MessageRow.session_id == session_id,
                )
            )
            source_asset_id = db.scalar(
                select(VisualizationSelectionRow.asset_id)
                .where(
                    VisualizationSelectionRow.session_id == session_id,
                    VisualizationSelectionRow.decision == "selected",
                )
                .order_by(
                    VisualizationSelectionRow.created_at.desc(),
                    VisualizationSelectionRow.iteration_id.desc(),
                )
                .limit(1)
            )
            source_asset = db.scalar(
                select(AssetRow).where(
                    AssetRow.asset_id == source_asset_id,
                    AssetRow.session_id == session_id,
                    AssetRow.organization_id == organization_id,
                    AssetRow.kind == "generated",
                    AssetRow.status == AssetStatus.READY.value,
                )
            )
            if message is None:
                raise OwnershipMismatchError("Edit message does not belong to session")
            if source_asset is None:
                raise VisualizationSelectionConflictError(
                    "A selected READY Current Visual Asset is required"
                )
            row = IterativeEditRow(
                edit_id=edit_id,
                session_id=session_id,
                source_asset_id=source_asset.asset_id,
                starting_revision_id=starting_revision_id,
                initial_message_id=initial_message_id,
                created_at=created_at,
            )
            db.add(row)
        return self.get_iterative_edit(session_id, edit_id, organization_id)

    def get_iterative_edit(
        self, session_id: UUID, edit_id: UUID, organization_id: UUID
    ) -> IterativeEditRecord:
        self.get_design_session(session_id, organization_id)
        with self._session_factory() as db:
            row = db.scalar(
                select(IterativeEditRow).where(
                    IterativeEditRow.edit_id == edit_id,
                    IterativeEditRow.session_id == session_id,
                )
            )
            if row is None:
                raise OwnershipMismatchError("Iterative edit not found in organization scope")
            iteration_id = db.scalar(
                select(VisualizationIterationRow.iteration_id).where(
                    VisualizationIterationRow.iterative_edit_id == edit_id
                )
            )
            return IterativeEditRecord(
                edit_id=row.edit_id,
                session_id=row.session_id,
                source_asset_id=row.source_asset_id,
                starting_revision_id=row.starting_revision_id,
                initial_message_id=row.initial_message_id,
                created_at=self._utc(row.created_at),
                iteration_id=iteration_id,
            )

    def get_generation_edit_context(
        self, session_id: UUID, generation_run_id: UUID, organization_id: UUID
    ) -> GenerationEditContextRecord | None:
        self.get_design_session(session_id, organization_id)
        with self._session_factory() as db:
            row = db.scalar(
                select(GenerationRunRow).where(
                    GenerationRunRow.generation_run_id == generation_run_id,
                    GenerationRunRow.session_id == session_id,
                )
            )
            if row is None:
                raise OwnershipMismatchError("Generation run not found in organization scope")
            if row.iteration_id is None:
                return None
            iteration = db.get(VisualizationIterationRow, row.iteration_id)
            if iteration is None or iteration.iterative_edit_id is None:
                return None
            edit = db.get(IterativeEditRow, iteration.iterative_edit_id)
            asset = db.get(AssetRow, edit.source_asset_id) if edit else None
            message = db.get(MessageRow, edit.initial_message_id) if edit else None
            if (
                edit is None
                or asset is None
                or message is None
                or asset.session_id != session_id
                or asset.organization_id != organization_id
                or asset.status != AssetStatus.READY.value
            ):
                raise OwnershipMismatchError("Iterative edit lineage is invalid")
            return GenerationEditContextRecord(
                source_asset=self._asset(asset),
                change_request=message.content,
            )

    def list_visualization_iterations(
        self, session_id: UUID, organization_id: UUID
    ) -> tuple[VisualizationIterationRecord, ...]:
        self.get_design_session(session_id, organization_id)
        with self._session_factory() as db:
            ids = db.scalars(
                select(VisualizationIterationRow.iteration_id)
                .where(VisualizationIterationRow.session_id == session_id)
                .order_by(
                    VisualizationIterationRow.created_at,
                    VisualizationIterationRow.iteration_id,
                )
            ).all()
        return tuple(
            self.get_visualization_iteration(session_id, iteration_id, organization_id)
            for iteration_id in ids
        )

    def decide_visualization_iteration(
        self,
        *,
        session_id: UUID,
        iteration_id: UUID,
        organization_id: UUID,
        principal_id: UUID,
        decision: str,
        asset_id: UUID | None,
        created_at: datetime,
    ) -> VisualizationIterationRecord:
        if decision not in {"selected", "rejected"} or (
            (asset_id is not None) != (decision == "selected")
        ):
            raise ValueError("Visualization decision is invalid")
        with self._session_factory.begin() as db:
            if (
                db.scalar(self._scoped_session_query(session_id, organization_id).with_for_update())
                is None
            ):
                raise OwnershipMismatchError("Session not found in organization scope")
            iteration = db.scalar(
                select(VisualizationIterationRow)
                .where(
                    VisualizationIterationRow.iteration_id == iteration_id,
                    VisualizationIterationRow.session_id == session_id,
                    VisualizationIterationRow.session_id.in_(
                        self._scoped_session_ids(organization_id)
                    ),
                )
                .with_for_update()
            )
            if iteration is None:
                raise OwnershipMismatchError(
                    "Visualization iteration not found in organization scope"
                )
            nonterminal_run = db.scalar(
                select(GenerationRunRow.generation_run_id)
                .where(
                    GenerationRunRow.iteration_id == iteration_id,
                    GenerationRunRow.status.in_(
                        (GenerationStatus.PENDING.value, GenerationStatus.RUNNING.value)
                    ),
                )
                .limit(1)
            )
            if nonterminal_run is not None:
                raise VisualizationSelectionConflictError(
                    "Visualization iteration is not ready for a decision"
                )
            existing = db.get(VisualizationSelectionRow, iteration_id)
            if existing is not None:
                if existing.decision != decision or existing.asset_id != asset_id:
                    raise VisualizationSelectionConflictError(
                        "Visualization iteration already has a different decision"
                    )
            else:
                if asset_id is not None:
                    asset = db.scalar(
                        select(AssetRow)
                        .join(
                            GenerationRunRow,
                            GenerationRunRow.generation_run_id == AssetRow.generation_run_id,
                        )
                        .where(
                            AssetRow.asset_id == asset_id,
                            AssetRow.session_id == session_id,
                            AssetRow.organization_id == organization_id,
                            AssetRow.status == AssetStatus.READY.value,
                            GenerationRunRow.iteration_id == iteration_id,
                        )
                    )
                    if asset is None:
                        raise OwnershipMismatchError(
                            "Asset not found in visualization iteration scope"
                        )
                db.add(
                    VisualizationSelectionRow(
                        iteration_id=iteration_id,
                        session_id=session_id,
                        asset_id=asset_id,
                        decision=decision,
                        selected_by_principal_id=principal_id,
                        created_at=created_at,
                    )
                )
        return self.get_visualization_iteration(session_id, iteration_id, organization_id)

    def get_current_visual_asset_id(self, session_id: UUID, organization_id: UUID) -> UUID | None:
        self.get_design_session(session_id, organization_id)
        with self._session_factory() as db:
            return db.scalar(
                select(VisualizationSelectionRow.asset_id)
                .where(
                    VisualizationSelectionRow.session_id == session_id,
                    VisualizationSelectionRow.decision == "selected",
                )
                .order_by(
                    VisualizationSelectionRow.created_at.desc(),
                    VisualizationSelectionRow.iteration_id.desc(),
                )
                .limit(1)
            )

    def list_pending_generation_dispatches(
        self, batch_size: int
    ) -> tuple[PendingGenerationDispatch, ...]:
        if isinstance(batch_size, bool) or not 1 <= batch_size <= 100:
            raise ValueError("batch_size must be between 1 and 100")
        with self._session_factory() as db:
            rows = db.execute(
                select(
                    GenerationDispatchOutboxRow,
                    GenerationRunRow.session_id,
                    ProjectRow.organization_id,
                )
                .join(GenerationRunRow)
                .join(DesignSessionRow, DesignSessionRow.session_id == GenerationRunRow.session_id)
                .join(ProjectRow, ProjectRow.project_id == DesignSessionRow.project_id)
                .where(GenerationDispatchOutboxRow.published_at.is_(None))
                .order_by(
                    GenerationDispatchOutboxRow.created_at,
                    GenerationDispatchOutboxRow.generation_run_id,
                )
                .limit(batch_size)
            ).all()
            return tuple(
                PendingGenerationDispatch(
                    task=GenerationTaskEnvelope(
                        generation_run_id=outbox.generation_run_id,
                        session_id=session_id,
                        organization_id=organization_id,
                    ),
                    created_at=outbox.created_at,
                )
                for outbox, session_id, organization_id in rows
            )

    def mark_generation_dispatch_published(
        self, generation_run_id: UUID, published_at: datetime
    ) -> datetime:
        with self._session_factory.begin() as db:
            row = db.get(GenerationDispatchOutboxRow, generation_run_id)
            if row is None:
                raise NotFoundError("Generation dispatch not found")
            if row.published_at is None:
                row.published_at = published_at
            return row.published_at

    def get_generation_dispatch(self, generation_run_id: UUID) -> GenerationDispatchOutboxRow:
        with self._session_factory() as db:
            row = db.get(GenerationDispatchOutboxRow, generation_run_id)
            if row is None:
                raise NotFoundError("Generation dispatch not found")
            db.expunge(row)
            return row

    def list_stale_running_generation_runs(
        self, cutoff: datetime, batch_size: int
    ) -> tuple[StaleGenerationRunCandidate, ...]:
        if isinstance(batch_size, bool) or not 1 <= batch_size <= 100:
            raise ValueError("batch_size must be between 1 and 100")
        with self._session_factory() as db:
            rows = db.execute(
                select(
                    GenerationRunRow.generation_run_id,
                    GenerationRunRow.session_id,
                    ProjectRow.organization_id,
                    GenerationRunRow.started_at,
                )
                .join(DesignSessionRow, DesignSessionRow.session_id == GenerationRunRow.session_id)
                .join(ProjectRow, ProjectRow.project_id == DesignSessionRow.project_id)
                .where(
                    GenerationRunRow.status == GenerationStatus.RUNNING.value,
                    GenerationRunRow.started_at.is_not(None),
                    GenerationRunRow.started_at <= cutoff,
                )
                .order_by(GenerationRunRow.started_at, GenerationRunRow.generation_run_id)
                .limit(batch_size)
            ).all()
            return tuple(
                StaleGenerationRunCandidate(
                    generation_run_id=generation_run_id,
                    session_id=session_id,
                    organization_id=organization_id,
                    started_at=self._utc(started_at),
                )
                for generation_run_id, session_id, organization_id, started_at in rows
            )

    def fail_stale_generation_run(
        self,
        generation_run_id: UUID,
        *,
        cutoff: datetime,
        completed_at: datetime,
    ) -> bool:
        """Atomically classify one sufficiently old RUNNING run as terminal FAILED."""
        with self._session_factory.begin() as db:
            result = db.execute(
                update(GenerationRunRow)
                .where(
                    GenerationRunRow.generation_run_id == generation_run_id,
                    GenerationRunRow.status == GenerationStatus.RUNNING.value,
                    GenerationRunRow.started_at.is_not(None),
                    GenerationRunRow.started_at <= cutoff,
                )
                .values(
                    status=GenerationStatus.FAILED.value,
                    error_code=GenerationErrorCode.EXECUTION_STALE.value,
                    error_detail="Generation execution exceeded the recovery deadline",
                    completed_at=completed_at,
                )
            )
            return result.rowcount == 1

    def create_generation_retry_with_dispatch(
        self,
        *,
        parent_generation_run_id: UUID,
        session_id: UUID,
        organization_id: UUID,
        new_generation_run_id: UUID,
        created_at: datetime,
    ) -> GenerationRetryCreation:
        """Idempotently create one exact-input retry child and durable dispatch."""
        with self._session_factory.begin() as db:
            if (
                db.scalar(self._scoped_session_query(session_id, organization_id).with_for_update())
                is None
            ):
                raise OwnershipMismatchError("Session not found in organization scope")
            parent = db.scalar(
                select(GenerationRunRow)
                .where(
                    GenerationRunRow.generation_run_id == parent_generation_run_id,
                    GenerationRunRow.session_id == session_id,
                    GenerationRunRow.session_id.in_(self._scoped_session_ids(organization_id)),
                )
                .with_for_update()
            )
            if parent is None:
                raise OwnershipMismatchError("Generation run not found in organization scope")
            if parent.status != GenerationStatus.FAILED.value:
                raise GenerationRetryNotAllowedError("Generation run is not eligible for retry")

            child = db.scalar(
                select(GenerationRunRow).where(
                    GenerationRunRow.parent_generation_run_id == parent_generation_run_id
                )
            )
            created = child is None
            if child is None:
                child_run = GenerationRun(
                    generation_run_id=new_generation_run_id,
                    session_id=parent.session_id,
                    prompt_revision_id=parent.prompt_revision_id,
                    prompt_content_hash=parent.prompt_content_hash,
                    profile_id=parent.profile_id,
                    profile_version=parent.profile_version,
                    provider=parent.provider,
                    model=parent.model,
                    configuration=parent.configuration,
                    status=GenerationStatus.PENDING,
                    attempt=parent.attempt + 1,
                    parent_generation_run_id=parent.generation_run_id,
                    created_at=created_at,
                )
                child = self._generation_row(child_run)
                child.iteration_id = parent.iteration_id
                db.add(child)
                db.flush()
                outbox = GenerationDispatchOutboxRow(
                    generation_run_id=child.generation_run_id,
                    created_at=created_at,
                    published_at=None,
                )
                db.add(outbox)
            else:
                child_run = self._generation_run(child)
                outbox = db.get(GenerationDispatchOutboxRow, child.generation_run_id)
                if outbox is None:
                    raise GenerationStateConflictError("Retry generation dispatch is missing")

            dispatch = None
            if outbox.published_at is None:
                dispatch = PendingGenerationDispatch(
                    task=GenerationTaskEnvelope(
                        generation_run_id=child.generation_run_id,
                        session_id=child.session_id,
                        organization_id=organization_id,
                    ),
                    created_at=self._utc(outbox.created_at),
                )
            return GenerationRetryCreation(run=child_run, dispatch=dispatch, created=created)

    def list_generation_runs_for_asset_reconciliation(
        self, cutoff: datetime, batch_size: int
    ) -> tuple[GenerationAssetMaintenanceCandidate, ...]:
        return self._list_generation_asset_maintenance_candidates(
            status=GenerationStatus.SUCCEEDED,
            cutoff=cutoff,
            progress_column=GenerationRunRow.assets_reconciled_at,
            batch_size=batch_size,
        )

    def mark_generation_assets_reconciled(
        self, generation_run_id: UUID, reconciled_at: datetime
    ) -> bool:
        with self._session_factory.begin() as db:
            result = db.execute(
                update(GenerationRunRow)
                .where(
                    GenerationRunRow.generation_run_id == generation_run_id,
                    GenerationRunRow.status == GenerationStatus.SUCCEEDED.value,
                    GenerationRunRow.assets_reconciled_at.is_(None),
                )
                .values(assets_reconciled_at=reconciled_at)
            )
            return result.rowcount == 1

    def list_failed_generation_runs_for_orphan_cleanup(
        self, cutoff: datetime, batch_size: int
    ) -> tuple[GenerationAssetMaintenanceCandidate, ...]:
        return self._list_generation_asset_maintenance_candidates(
            status=GenerationStatus.FAILED,
            cutoff=cutoff,
            progress_column=GenerationRunRow.orphan_cleanup_completed_at,
            batch_size=batch_size,
        )

    def mark_generation_orphan_cleanup_completed(
        self, generation_run_id: UUID, completed_at: datetime
    ) -> bool:
        with self._session_factory.begin() as db:
            result = db.execute(
                update(GenerationRunRow)
                .where(
                    GenerationRunRow.generation_run_id == generation_run_id,
                    GenerationRunRow.status == GenerationStatus.FAILED.value,
                    GenerationRunRow.orphan_cleanup_completed_at.is_(None),
                )
                .values(orphan_cleanup_completed_at=completed_at)
            )
            return result.rowcount == 1

    def get_generation_run(
        self, session_id: UUID, generation_run_id: UUID, organization_id: UUID
    ) -> GenerationRun:
        self.get_design_session(session_id, organization_id)
        with self._session_factory() as db:
            row = db.scalar(
                select(GenerationRunRow).where(
                    GenerationRunRow.session_id == session_id,
                    GenerationRunRow.generation_run_id == generation_run_id,
                )
            )
            if row is None:
                raise NotFoundError("Generation run not found")
            return self._generation_run(row)

    def list_generation_runs(
        self, session_id: UUID, organization_id: UUID
    ) -> tuple[GenerationRun, ...]:
        self.get_design_session(session_id, organization_id)
        with self._session_factory() as db:
            rows = db.scalars(
                select(GenerationRunRow)
                .where(GenerationRunRow.session_id == session_id)
                .order_by(GenerationRunRow.created_at, GenerationRunRow.generation_run_id)
            ).all()
            return tuple(self._generation_run(row) for row in rows)

    def find_asset(self, asset_id: UUID, organization_id: UUID) -> Asset | None:
        with self._session_factory() as db:
            row = db.scalar(
                select(AssetRow).where(
                    AssetRow.asset_id == asset_id,
                    AssetRow.organization_id == organization_id,
                    AssetRow.session_id.in_(self._scoped_session_ids(organization_id)),
                )
            )
            return self._asset(row) if row is not None else None

    def get_asset(self, session_id: UUID, asset_id: UUID, organization_id: UUID) -> Asset:
        self.get_design_session(session_id, organization_id)
        with self._session_factory() as db:
            row = db.scalar(
                select(AssetRow).where(
                    AssetRow.asset_id == asset_id,
                    AssetRow.session_id == session_id,
                    AssetRow.organization_id == organization_id,
                )
            )
            if row is None:
                raise OwnershipMismatchError("Asset not found in session organization scope")
            return self._asset(row)

    def list_assets(self, session_id: UUID, organization_id: UUID) -> tuple[Asset, ...]:
        self.get_design_session(session_id, organization_id)
        with self._session_factory() as db:
            rows = db.scalars(
                select(AssetRow)
                .where(
                    AssetRow.session_id == session_id,
                    AssetRow.organization_id == organization_id,
                )
                .order_by(AssetRow.created_at, AssetRow.asset_id)
            ).all()
            return tuple(self._asset(row) for row in rows)

    def create_pending_asset(self, asset: Asset) -> Asset:
        asset = validate_asset_object_key(Asset.model_validate(asset))
        if asset.status is not AssetStatus.PENDING:
            raise ValueError("A new asset must be pending")
        try:
            with self._session_factory.begin() as db:
                session = db.scalar(
                    select(DesignSessionRow)
                    .join(ProjectRow, ProjectRow.project_id == DesignSessionRow.project_id)
                    .where(
                        DesignSessionRow.session_id == asset.session_id,
                        DesignSessionRow.project_id == asset.project_id,
                        DesignSessionRow.deleted_at.is_(None),
                        ProjectRow.organization_id == asset.organization_id,
                    )
                    .with_for_update()
                )
                if session is None:
                    raise OwnershipMismatchError(
                        "Asset session, project, and organization scope do not agree"
                    )
                if asset.parent_asset_id is not None:
                    parent = db.scalar(
                        select(AssetRow).where(
                            AssetRow.asset_id == asset.parent_asset_id,
                            AssetRow.organization_id == asset.organization_id,
                            AssetRow.project_id == asset.project_id,
                            AssetRow.session_id == asset.session_id,
                        )
                    )
                    if parent is None:
                        raise OwnershipMismatchError("Parent asset not found in asset scope")
                if asset.generation_run_id is not None:
                    run_row = db.scalar(
                        select(GenerationRunRow).where(
                            GenerationRunRow.generation_run_id == asset.generation_run_id,
                            GenerationRunRow.session_id == asset.session_id,
                        )
                    )
                    if run_row is None:
                        raise OwnershipMismatchError("Generation run not found in asset scope")
                    run = self._generation_run(run_row)
                    if run.status is not GenerationStatus.SUCCEEDED or run.result is None:
                        raise AssetLineageError(
                            "Generated assets require a succeeded generation run"
                        )
                    output = next(
                        (
                            item
                            for item in run.result.outputs
                            if item.ordinal == asset.generation_output_ordinal
                        ),
                        None,
                    )
                    if output is None:
                        raise AssetLineageError("Generation output ordinal does not exist")
                    if output.media_type != "image":
                        raise AssetLineageError("Generation output is not an image")
                    if output.provider_output_id != asset.provider_output_id:
                        raise AssetLineageError(
                            "Provider output ID does not match generation output"
                        )
                db.add(self._asset_row(asset))
        except IntegrityError as exc:
            raise AssetConflictError(
                "Asset identity, object key, or generation output already exists"
            ) from exc
        return asset

    def mark_asset_ready(self, asset_id: UUID, organization_id: UUID, ready_at: datetime) -> Asset:
        with self._session_factory.begin() as db:
            row = self._pending_asset_row(db, asset_id, organization_id)
            row.status = AssetStatus.READY.value
            row.ready_at = ready_at
            return self._asset(row)

    def mark_asset_failed(
        self,
        asset_id: UUID,
        organization_id: UUID,
        error_code: AssetErrorCode,
        error_detail: str,
        failed_at: datetime,
    ) -> Asset:
        error_code = AssetErrorCode(error_code)
        with self._session_factory.begin() as db:
            row = self._pending_asset_row(db, asset_id, organization_id)
            row.status = AssetStatus.FAILED.value
            row.failed_at = failed_at
            row.error_code = error_code.value
            row.error_detail = error_detail
            return self._asset(row)

    def claim_generation_run(
        self,
        session_id: UUID,
        generation_run_id: UUID,
        organization_id: UUID,
        started_at: datetime,
    ) -> GenerationRun:
        with self._session_factory.begin() as db:
            scoped_sessions = self._scoped_session_ids(organization_id)
            result = db.execute(
                update(GenerationRunRow)
                .where(
                    GenerationRunRow.generation_run_id == generation_run_id,
                    GenerationRunRow.session_id == session_id,
                    GenerationRunRow.session_id.in_(scoped_sessions),
                    GenerationRunRow.status == GenerationStatus.PENDING.value,
                )
                .values(status=GenerationStatus.RUNNING.value, started_at=started_at)
            )
            if result.rowcount != 1:
                existing = db.scalar(
                    select(GenerationRunRow.status).where(
                        GenerationRunRow.generation_run_id == generation_run_id,
                        GenerationRunRow.session_id == session_id,
                        GenerationRunRow.session_id.in_(scoped_sessions),
                    )
                )
                if existing is None:
                    raise OwnershipMismatchError("Generation run not found in organization scope")
                raise GenerationStateConflictError(
                    f"Generation run cannot be claimed from {existing} status"
                )
            row = db.get(GenerationRunRow, generation_run_id)
            return self._generation_run(row)

    def complete_generation_run(
        self,
        session_id: UUID,
        generation_run_id: UUID,
        organization_id: UUID,
        result: GenerationResult,
        completed_at: datetime,
    ) -> GenerationRun:
        result = GenerationResult.model_validate(result)
        with self._session_factory.begin() as db:
            row = self._running_generation_row(db, session_id, generation_run_id, organization_id)
            prompt = db.get(PromptRevisionRow, row.prompt_revision_id)
            compiled = self._compiled_prompt(prompt)
            request = GenerationRequest(
                generation_run_id=row.generation_run_id,
                prompt_revision_id=row.prompt_revision_id,
                compiled_prompt=compiled,
                provider=row.provider,
                model=row.model,
                configuration=row.configuration,
            )
            result = validate_generation_result(request, result)
            row.status = GenerationStatus.SUCCEEDED.value
            row.provider_request_id = result.provider_request_id
            row.result_payload = result.model_dump(mode="json")
            row.completed_at = completed_at
            return self._generation_run(row)

    def fail_generation_run(
        self,
        session_id: UUID,
        generation_run_id: UUID,
        organization_id: UUID,
        error_code: GenerationErrorCode,
        error_detail: str,
        completed_at: datetime,
    ) -> GenerationRun:
        error_code = GenerationErrorCode(error_code)
        with self._session_factory.begin() as db:
            row = self._running_generation_row(db, session_id, generation_run_id, organization_id)
            row.status = GenerationStatus.FAILED.value
            row.error_code = error_code.value
            row.error_detail = error_detail
            row.completed_at = completed_at
            return self._generation_run(row)

    def list_question_events(
        self, session_id: UUID, organization_id: UUID
    ) -> tuple[QuestionEventRow, ...]:
        self.get_design_session(session_id, organization_id)
        with self._session_factory() as db:
            rows = db.scalars(
                select(QuestionEventRow)
                .where(QuestionEventRow.session_id == session_id)
                .order_by(QuestionEventRow.created_at, QuestionEventRow.event_id)
            ).all()
            for row in rows:
                db.expunge(row)
            return tuple(rows)

    @staticmethod
    def _revision_row(
        session_id: UUID, revision: AnyDesignRevision | object
    ) -> SpecificationRevisionRow:
        revision = validate_design_revision(revision)
        payload = revision.model_dump(mode="json")
        return SpecificationRevisionRow(
            revision_id=revision.revision_id,
            session_id=session_id,
            design_id=revision.design_id,
            revision_number=revision.revision,
            parent_revision_id=revision.parent_revision_id,
            schema_version=revision.schema_version,
            created_at=revision.created_at,
            event_data=revision.event.model_dump(mode="json"),
            snapshot=payload,
        )

    @staticmethod
    def _domain_revision(row: SpecificationRevisionRow) -> AnyDesignRevision:
        revision = validate_design_revision(row.snapshot)
        if revision.schema_version != row.schema_version:
            raise ValueError("Stored revision schema version does not match snapshot")
        return revision

    @staticmethod
    def _validate_prompt_row(row: PromptRevisionRow, compiled: CompiledPrompt) -> None:
        expected = (
            row.specification_revision_id,
            row.prompt_schema_version,
            row.compiler_version,
            row.template_id,
            row.template_version,
            row.template_artifact_version,
            row.compiled_text,
            row.content_hash,
        )
        actual = (
            compiled.specification_revision_id,
            compiled.schema_version,
            compiled.compiler_version,
            compiled.template_id,
            compiled.template_version,
            compiled.template_artifact_version,
            compiled.prompt_text,
            compiled.content_hash,
        )
        if expected != actual or row.structured_payload != compiled.model_dump(mode="json"):
            raise ValueError("Prompt revision relational metadata does not match compiled payload")

    @classmethod
    def _compiled_prompt(cls, row: PromptRevisionRow) -> CompiledPrompt:
        compiled = CompiledPrompt.model_validate(row.structured_payload)
        cls._validate_prompt_row(row, compiled)
        return compiled

    @classmethod
    def _reference_binding(cls, row: ReferenceBindingRow) -> ReferenceBinding:
        try:
            binding = ReferenceBinding.model_validate(row.payload)
        except ValidationError as exc:
            raise ReferenceBindingIntegrityError(
                "stored reference binding payload is invalid"
            ) from exc
        if (
            binding.binding_id != row.binding_id
            or binding.asset_id != str(row.asset_id)
            or binding.contract_version != row.contract_version
            or cls._canonical_hash(binding.model_dump(mode="json")) != row.content_hash
        ):
            raise ReferenceBindingIntegrityError(
                "stored reference binding metadata does not match payload"
            )
        return binding

    @classmethod
    def _visualization_verification(
        cls, row: VisualizationVerificationRow
    ) -> VisualizationVerificationResult:
        try:
            result = VisualizationVerificationResult.model_validate(row.payload)
        except ValidationError as exc:
            raise VisualizationVerificationIntegrityError(
                "stored verification payload is invalid"
            ) from exc
        subject = result.subject
        expected = (
            subject.generation_run_id == str(row.generation_run_id),
            subject.asset_id == (str(row.asset_id) if row.asset_id else None),
            subject.design_revision_id
            == (str(row.design_revision_id) if row.design_revision_id else None),
            subject.previous_asset_id
            == (str(row.previous_asset_id) if row.previous_asset_id else None),
            result.contract_version == row.contract_version,
            cls._canonical_hash(result.model_dump(mode="json")) == row.content_hash,
        )
        if not all(expected):
            raise VisualizationVerificationIntegrityError(
                "stored verification metadata does not match payload"
            )
        return result

    def _knowledge_release_pin(
        self, session: DesignSessionRow, *, db: Session | None = None
    ) -> KnowledgeReleasePinRecord:
        values = (
            session.knowledge_package_id,
            session.knowledge_artifact_version,
            session.knowledge_runtime_sha256,
            session.knowledge_validation_report_sha256,
        )
        if any(value is None for value in values):
            raise NotFoundError("Session has no verified Knowledge release pin")
        binding = None
        with self._session_factory() if db is None else nullcontext(db) as db:
            first_cycle = db.scalar(
                select(EnrichmentCycleRow).where(
                    EnrichmentCycleRow.session_id == session.session_id,
                    EnrichmentCycleRow.cycle_number == 1,
                )
            )
            version = first_cycle.knowledge_contract_version if first_cycle else None
            row = db.get(KnowledgeReleaseBindingRow, session.session_id)
            if row is not None:
                try:
                    binding = KnowledgeReleaseBinding.model_validate(row.payload)
                except ValueError as exc:
                    raise EnrichmentIntegrityError("Invalid stored Knowledge binding") from exc
                project = db.get(ProjectRow, session.project_id)
                if (
                    binding.content_hash != row.content_hash
                    or binding.release_identity != values
                    or binding.knowledge_contract_version != version
                    or project.organization_id != row.organization_id
                ):
                    raise EnrichmentIntegrityError("Stored Knowledge binding identity mismatch")
            elif version is not None:
                raise EnrichmentIntegrityError("Session Knowledge binding is missing")
        return KnowledgeReleasePinRecord(
            session_id=session.session_id,
            package_id=values[0],
            artifact_version=values[1],
            runtime_sha256=values[2],
            validation_report_sha256=values[3],
            binding=binding,
        )

    @classmethod
    def _enrichment_cycle_record(
        cls,
        row: EnrichmentCycleRow,
        session_pin: KnowledgeReleasePinRecord,
        *,
        db=None,
        session=None,
    ) -> EnrichmentCycleRecord:
        try:
            result = _decode_enrichment_payload(row.result_payload)
        except ValidationError as exc:
            raise EnrichmentIntegrityError("stored enrichment result is invalid") from exc
        row_identity = (
            row.knowledge_package_id,
            row.knowledge_artifact_version,
            row.knowledge_runtime_sha256,
            row.knowledge_validation_report_sha256,
        )
        result_identity = (
            result.knowledge_package_id,
            result.knowledge_artifact_version,
            result.knowledge_runtime_sha256,
            result.knowledge_validation_report_sha256,
        )
        pin_identity = (
            session_pin.package_id,
            session_pin.artifact_version,
            session_pin.runtime_sha256,
            session_pin.validation_report_sha256,
        )
        if (
            result.knowledge_validation_report_sha256 is None
            or result.design_revision_id != str(row.specification_revision_id)
            or row.enrichment_version != result.enrichment_version
            or row.content_hash != result.content_hash
            or row_identity != result_identity
            or row_identity != pin_identity
        ):
            raise EnrichmentIntegrityError(
                "stored enrichment relational metadata does not match its result payload"
            )
        if db is not None and session is not None:
            cls._validate_f04_snapshot(db, session, result, row.specification_revision_id)
        return EnrichmentCycleRecord(
            enrichment_cycle_id=row.enrichment_cycle_id,
            source_contract=row.source_contract,
            session_id=row.session_id,
            cycle_number=row.cycle_number,
            specification_revision_id=row.specification_revision_id,
            release_pin=session_pin,
            result=result,
            created_at=PersistenceRepository._utc(row.created_at),
        )

    @classmethod
    def _prepare_clarification_plan(
        cls,
        *,
        clarification_plan_id: UUID | None,
        clarification_plan_payload: dict | None,
        session_id: UUID,
        specification_revision_id: UUID,
        release_identity: tuple[str, str, str, str],
    ) -> dict | None:
        if (clarification_plan_id is None) != (clarification_plan_payload is None):
            raise ClarificationPlanIntegrityError(
                "clarification plan identity and payload must be supplied together"
            )
        if clarification_plan_payload is None:
            return None
        payload = cls._verified_payload_hash(
            clarification_plan_payload,
            hash_field="content_hash",
            error_type=ClarificationPlanIntegrityError,
        )
        try:
            supplied_release = (
                payload["knowledge_package_id"],
                payload["knowledge_artifact_version"],
                payload["knowledge_runtime_sha256"],
                payload["knowledge_validation_report_sha256"],
            )
            valid = (
                payload["plan_version"] in {"1.1.0", "2.0.0"}
                and UUID(payload["design_revision_id"]) == specification_revision_id
                and supplied_release == release_identity
                and isinstance(payload["question_artifact_version"], str)
                and isinstance(payload["rules_artifact_version"], str)
                and isinstance(payload["questions"], list)
                and isinstance(payload["unasked_evidence"], list)
                and isinstance(payload["constraint_evidence"], list)
            )
        except (KeyError, TypeError, ValueError) as exc:
            raise ClarificationPlanIntegrityError("clarification plan payload is invalid") from exc
        if not valid:
            raise ClarificationPlanIntegrityError(
                "clarification plan lineage does not match its enrichment cycle"
            )
        if payload["plan_version"] == "2.0.0":
            try:
                if (
                    UUID(payload["plan_id"]) != clarification_plan_id
                    or UUID(payload["scope"]["session_id"]) != session_id
                    or payload["contract_profile"] != "jewelai.prompt-enrichment.f04/2.0.0"
                    or (payload["question_artifact_version"], payload["rules_artifact_version"])
                    != ("2.0.0", "2.0.0")
                ):
                    raise ValueError("F plan context mismatch")
            except (KeyError, TypeError, ValueError) as exc:
                raise ClarificationPlanIntegrityError("F plan context is invalid") from exc
        return payload

    @staticmethod
    def _add_clarification_plan(
        db: Session,
        *,
        clarification_plan_id: UUID,
        organization_id: UUID,
        session: DesignSessionRow,
        cycle: EnrichmentCycleRow,
        payload: dict,
        created_at: datetime,
    ) -> None:
        if (payload["plan_version"] == "2.0.0") != (
            (session.question_artifact_version, session.rules_artifact_version)
            == ("2.0.0", "2.0.0")
        ):
            raise ClarificationPlanIntegrityError("Mixed session/plan contract profile")
        if (
            payload["question_artifact_version"] != session.question_artifact_version
            or payload["rules_artifact_version"] != session.rules_artifact_version
        ):
            raise ClarificationPlanIntegrityError(
                "clarification plan artifacts do not match the session"
            )
        result = _decode_enrichment_payload(cycle.result_payload)
        PersistenceRepository._validate_f04_snapshot(
            db, session, result, cycle.specification_revision_id
        )
        if payload["plan_version"] == "2.0.0":
            PersistenceRepository._validate_release_identity(session, payload)
            if (
                payload["enrichment_result_hash"] != cycle.content_hash
                or UUID(payload["enrichment_cycle_id"]) != cycle.enrichment_cycle_id
                or payload["enrichment_cycle_number"] != cycle.cycle_number
                or payload["revision_sha256"]
                != result.availability_overlay.canonical_revision_sha256
                or UUID(payload["scope"]["organization_id"]) != organization_id
                or payload["scope"] != result.scope.model_dump(mode="json")
            ):
                raise ClarificationPlanIntegrityError("F plan/cycle scope or hash mismatch")
        db.add(
            ClarificationPlanRow(
                clarification_plan_id=clarification_plan_id,
                organization_id=organization_id,
                session_id=session.session_id,
                enrichment_cycle_id=cycle.enrichment_cycle_id,
                specification_revision_id=cycle.specification_revision_id,
                plan_version=payload["plan_version"],
                knowledge_package_id=payload["knowledge_package_id"],
                knowledge_artifact_version=payload["knowledge_artifact_version"],
                knowledge_runtime_sha256=payload["knowledge_runtime_sha256"],
                knowledge_validation_report_sha256=payload["knowledge_validation_report_sha256"],
                dictionary_artifact_version=session.dictionary_artifact_version,
                question_artifact_version=payload["question_artifact_version"],
                rules_artifact_version=payload["rules_artifact_version"],
                plan_payload=payload,
                content_hash=payload["content_hash"],
                created_at=created_at,
            )
        )

    @classmethod
    def _validate_f04_snapshot(cls, db, session, result, revision_id):
        if result.enrichment_version == "3.0.0":
            current = cls._domain_revision(
                cls._locked_revision(db, session.session_id, revision_id)
            )
            oid = db.scalar(
                select(ProjectRow.organization_id).where(
                    ProjectRow.project_id == session.project_id
                )
            )
            pins = result.context.artifact_pins
            if (
                result.context.scope
                != EvidenceScope(
                    organization_id=oid, session_id=session.session_id, design_id=current.design_id
                )
                or result.protection_projection.current_revision_sha256 != evidence_hash(current)
                or (
                    pins.design_schema_version,
                    pins.role_artifact_version,
                    pins.dictionary_artifact_version,
                    pins.question_artifact_version,
                    pins.rules_artifact_version,
                    pins.prompt_template_artifact_version,
                )
                != (
                    session.design_schema_version,
                    session.role_artifact_version,
                    session.dictionary_artifact_version,
                    session.question_artifact_version,
                    session.rules_artifact_version,
                    session.prompt_artifact_version,
                )
            ):
                raise EnrichmentIntegrityError("Continuation scope/artifacts mismatch")
            return cls._validate_f04_snapshot(db, session, result.native, revision_id)
        f04 = (session.question_artifact_version, session.rules_artifact_version) == (
            "2.0.0",
            "2.0.0",
        )
        if (result.enrichment_version == "2.0.0") != f04:
            raise EnrichmentIntegrityError("Session/enrichment profile mismatch")
        if not f04:
            return
        current = cls._domain_revision(cls._locked_revision(db, session.session_id, revision_id))
        organization_id = db.scalar(
            select(ProjectRow.organization_id).where(ProjectRow.project_id == session.project_id)
        )
        scope = EvidenceScope(
            organization_id=organization_id,
            session_id=session.session_id,
            design_id=current.design_id,
        )
        try:
            source = cls._domain_revision(
                cls._locked_revision(db, session.session_id, result.context.source_revision_id)
            )
            pins = result.context.artifact_pins
            if (
                result.scope != scope
                or source.design_id != current.design_id
                or evidence_hash(source) != result.context.source_revision_sha256
                or (
                    pins.role_artifact_version,
                    pins.dictionary_artifact_version,
                    pins.question_artifact_version,
                    pins.rules_artifact_version,
                    pins.prompt_template_artifact_version,
                )
                != (
                    session.role_artifact_version,
                    session.dictionary_artifact_version,
                    session.question_artifact_version,
                    session.rules_artifact_version,
                    session.prompt_artifact_version,
                )
            ):
                raise ValueError("F source scope or pins mismatch")
            validate_availability_overlay(result.availability_overlay, current, scope=scope)
        except (ValueError, KeyError, TypeError) as exc:
            raise EnrichmentIntegrityError("F canonical source failed scoped validation") from exc

    @classmethod
    def _validate_f04_result_evidence(cls, db, session, payload, parent, resulting):
        """Recheck actual target snapshots/source scope under the existing commit lock."""
        from jewelai_domain.clarification_state import TargetRef, build_availability_overlay
        from jewelai_domain.lock_protection import state_fields
        from jewelai_domain.models import KnownValue

        before = cls._domain_revision(parent)
        after = resulting or before
        organization_id = db.scalar(
            select(ProjectRow.organization_id).where(ProjectRow.project_id == session.project_id)
        )
        scope = EvidenceScope(
            organization_id=organization_id,
            session_id=session.session_id,
            design_id=before.design_id,
        )
        try:
            if (
                payload["scope"] != scope.model_dump(mode="json")
                or payload["contract_profile"] != "jewelai.prompt-enrichment.f04/2.0.0"
            ):
                raise ValueError("Result scope mismatch")
            targets = {
                e.target.concrete_target: e.target
                for e in build_availability_overlay(before, scope=scope).entries
            }
            old_fields = state_fields(before.design)
            new_fields = state_fields(after.design)
            accepted = payload["accepted_target_evidence"]
            for item in accepted:
                target = TargetRef.model_validate(item["target"])
                path = tuple(target.concrete_target.split("."))
                message = db.scalar(
                    select(MessageRow).where(
                        MessageRow.session_id == session.session_id,
                        MessageRow.message_id == UUID(item["source_message_id"]),
                    )
                )
                old = old_fields[path]
                new = new_fields[path]
                if (
                    targets.get(target.concrete_target) != target
                    or message is None
                    or message.actor != "user"
                    or not isinstance(new, KnownValue)
                    or item["before_revision_id"] != str(before.revision_id)
                    or item["after_revision_id"] != str(after.revision_id)
                    or item["before_state_sha256"] != evidence_hash(old)
                    or item["after_state_sha256"] != evidence_hash(new)
                    or item["accepted_dictionary_value"]
                    != (new.value if isinstance(new.value, str) else None)
                    or item["transition"] != ("APPLIED" if resulting else "NO_CHANGE")
                ):
                    raise ValueError("Accepted target is not the actual canonical transition")
            if payload["resolution_assertions"] and payload["outcome"] not in {
                "APPLIED",
                "NO_CHANGE",
                "REJECTED",
            }:
                raise ValueError("Unaccepted result cannot resolve a cause")
            for assertion in payload["resolution_assertions"]:
                index = assertion["accepted_target_evidence_index"]
                if assertion["method"] == "offer_rejected":
                    if payload.get("decision") != "REJECT" or index is not None:
                        raise ValueError("No real offer rejection")
                elif (
                    index is None
                    or isinstance(index, bool)
                    or index < 0
                    or index >= len(accepted)
                    or accepted[index]["target"] != assertion["target"]
                ):
                    raise ValueError("Resolution has no exact accepted target")
                target = TargetRef.model_validate(assertion["target"])
                if assertion["resulting_revision_id"] != str(after.revision_id) or assertion[
                    "post_state_sha256"
                ] != evidence_hash(new_fields[tuple(target.concrete_target.split("."))]):
                    raise ValueError("Resolution post-state mismatch")
        except (KeyError, TypeError, ValueError) as exc:
            raise EnrichmentIntegrityError(
                "F accepted-target evidence failed transactional validation"
            ) from exc

    def _clarification_plan_record(
        self,
        db: Session,
        row: ClarificationPlanRow,
        session: DesignSessionRow,
    ) -> ClarificationPlanRecord:
        if row.plan_version == "3.0.0":
            from jewelai_domain.preservation import contract_hash

            payload = row.plan_payload
            if payload.get("content_hash") != contract_hash(
                "jewelai.ClarificationPlan/3.0.0",
                {k: v for k, v in payload.items() if k != "content_hash"},
            ):
                raise ClarificationPlanIntegrityError("Continuation plan integrity mismatch")
        else:
            payload = self._verified_payload_hash(
                row.plan_payload,
                hash_field="content_hash",
                error_type=ClarificationPlanIntegrityError,
            )
        self._validate_release_identity(session, payload)
        cycle = db.scalar(
            select(EnrichmentCycleRow).where(
                EnrichmentCycleRow.enrichment_cycle_id == row.enrichment_cycle_id,
                EnrichmentCycleRow.session_id == row.session_id,
            )
        )
        organization_id = db.scalar(
            select(ProjectRow.organization_id).where(ProjectRow.project_id == session.project_id)
        )
        if cycle is None:
            raise ClarificationPlanIntegrityError(
                "stored clarification plan has no authoritative enrichment cycle"
            )
        if row.plan_version == "3.0.0":
            result = self._enrichment_cycle_record(
                cycle, self._knowledge_release_pin(session, db=db), db=db, session=session
            ).result
            core = payload["allocated_current_frame_core"]
            if (
                payload["context"] != result.context.model_dump(mode="json")
                or core["plan_id"] != str(row.clarification_plan_id)
                or core["enrichment_cycle_id"] != str(cycle.enrichment_cycle_id)
                or core["enrichment_cycle_number"] != cycle.cycle_number
                or core["enrichment_result_hash"] != cycle.content_hash
            ):
                raise ClarificationPlanIntegrityError("Continuation row/frame mismatch")
        try:
            mirrors = (
                row.organization_id == organization_id,
                row.session_id == session.session_id,
                cycle.specification_revision_id == row.specification_revision_id,
                row.plan_version == payload["plan_version"],
                row.specification_revision_id == UUID(payload["design_revision_id"]),
                row.knowledge_package_id == payload["knowledge_package_id"],
                row.knowledge_artifact_version == payload["knowledge_artifact_version"],
                row.knowledge_runtime_sha256 == payload["knowledge_runtime_sha256"],
                row.knowledge_validation_report_sha256
                == payload["knowledge_validation_report_sha256"],
                row.dictionary_artifact_version == session.dictionary_artifact_version,
                row.question_artifact_version == payload["question_artifact_version"],
                row.question_artifact_version == session.question_artifact_version,
                row.rules_artifact_version == payload["rules_artifact_version"],
                row.rules_artifact_version == session.rules_artifact_version,
                row.content_hash == payload["content_hash"],
            )
        except (KeyError, TypeError, ValueError) as exc:
            raise ClarificationPlanIntegrityError(
                "stored clarification plan metadata is invalid"
            ) from exc
        if not all(mirrors):
            raise ClarificationPlanIntegrityError(
                "stored clarification plan metadata does not match its payload"
            )
        return ClarificationPlanRecord(
            clarification_plan_id=row.clarification_plan_id,
            organization_id=row.organization_id,
            session_id=row.session_id,
            enrichment_cycle_id=row.enrichment_cycle_id,
            specification_revision_id=row.specification_revision_id,
            plan_payload=payload,
            content_hash=row.content_hash,
            created_at=self._utc(row.created_at),
        )

    @staticmethod
    def _canonical_hash(payload: object) -> str:
        canonical = json.dumps(
            payload,
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
        )
        return hashlib.sha256(canonical.encode("utf-8")).hexdigest()

    @classmethod
    def _verified_payload_hash(cls, payload, *, hash_field, error_type):
        if not isinstance(payload, dict) or not isinstance(payload.get(hash_field), str):
            raise error_type("stored result payload is invalid")
        verified = dict(payload)
        expected = verified.pop(hash_field)
        if cls._canonical_hash(verified) != expected:
            raise error_type("stored result content hash is invalid")
        return dict(payload)

    @staticmethod
    def _validate_release_identity(session: DesignSessionRow, payload: dict) -> None:
        f04 = (session.question_artifact_version, session.rules_artifact_version) == (
            "2.0.0",
            "2.0.0",
        )
        if not f04 and (session.question_artifact_version, session.rules_artifact_version) != (
            "1.0.0",
            "1.0.0",
        ):
            raise EnrichmentIntegrityError("Unsupported session profile tuple")
        new = any(
            payload.get(d) == "3.0.0"
            for d in ("plan_version", "answer_version", "correction_version")
        )
        if new:
            context = payload.get("context", {})
            if (
                context.get("retained_base") != ("F" if f04 else "L")
                or context.get("extension_profile") != "jewelai.prompt-enrichment.f05/1.0.0"
                or context.get("scope", {}).get("session_id") != str(session.session_id)
            ):
                raise EnrichmentIntegrityError("Continuation retained profile mismatch")
        else:
            for discriminator in ("plan_version", "answer_version", "correction_version"):
                if discriminator in payload and ((payload[discriminator] == "2.0.0") != f04):
                    raise EnrichmentIntegrityError("Mixed session/durable contract profile")
        if (
            f04
            and not new
            and payload.get("contract_profile") != "jewelai.prompt-enrichment.f04/2.0.0"
        ):
            raise EnrichmentIntegrityError("Missing F contract profile")
        stored = (
            session.knowledge_package_id,
            session.knowledge_artifact_version,
            session.knowledge_runtime_sha256,
            session.knowledge_validation_report_sha256,
        )
        try:
            supplied = (
                payload["knowledge_package_id"],
                payload["knowledge_artifact_version"],
                payload["knowledge_runtime_sha256"],
                payload["knowledge_validation_report_sha256"],
            )
        except KeyError as exc:
            raise KnowledgeReleasePinConflictError(
                "result has incomplete Knowledge release provenance"
            ) from exc
        if any(value is None for value in stored) or stored != supplied:
            raise KnowledgeReleasePinConflictError(
                "result Knowledge release does not match the persisted session pin"
            )

    @staticmethod
    def _locked_revision(
        db: Session, session_id: UUID, revision_id: UUID
    ) -> SpecificationRevisionRow:
        row = db.scalar(
            select(SpecificationRevisionRow)
            .where(
                SpecificationRevisionRow.session_id == session_id,
                SpecificationRevisionRow.revision_id == revision_id,
            )
            .with_for_update()
        )
        if row is None:
            raise OwnershipMismatchError("Product State revision does not belong to session")
        return row

    @staticmethod
    def _validate_next_revision(
        parent: SpecificationRevisionRow, revision: AnyDesignRevision | object
    ) -> None:
        revision = validate_design_revision(revision)
        if (
            revision.parent_revision_id != parent.revision_id
            or revision.design_id != parent.design_id
            or revision.revision != parent.revision_number + 1
            or revision.schema_version != parent.schema_version
        ):
            raise DuplicateRevisionError(
                "Revision must continue the stored design, schema, and sequence"
            )

    @classmethod
    def _clarification_answer_record(
        cls,
        db: Session,
        row: ClarificationAnswerRow,
        session: DesignSessionRow,
    ) -> ClarificationAnswerRecord:
        if row.result_payload.get("answer_version") == "3.0.0":
            return cls._continuation_answer_record(db, row, session)
        payload = cls._verified_payload_hash(
            row.result_payload,
            hash_field="content_hash",
            error_type=ClarificationDecisionIntegrityError,
        )
        cls._validate_release_identity(session, payload)
        try:
            previous = cls._locked_revision(db, row.session_id, row.previous_revision_id)
            resulting = (
                validate_design_revision(payload["resulting_revision"])
                if payload["resulting_revision"] is not None
                else None
            )
        except (KeyError, TypeError, ValueError, ValidationError) as exc:
            raise ClarificationDecisionIntegrityError(
                "stored clarification answer result is invalid"
            ) from exc
        try:
            mirrors = (
                row.session_id == UUID(payload["session_id"]),
                row.plan_content_hash == payload["plan_content_hash"],
                row.clarification_id == payload["clarification_id"],
                row.previous_revision_id == UUID(payload["previous_revision_id"]),
                row.new_revision_id
                == (UUID(payload["new_revision_id"]) if payload["new_revision_id"] else None),
                row.decision == payload["decision"],
                row.outcome == payload["outcome"],
                row.answer_hash == payload["answer_hash"],
                row.question_artifact_version == payload["question_artifact_version"],
                row.rules_artifact_version == payload["rules_artifact_version"],
                row.content_hash == payload["content_hash"],
            )
        except (KeyError, TypeError, ValueError) as exc:
            raise ClarificationDecisionIntegrityError(
                "stored clarification answer metadata is invalid"
            ) from exc
        if not all(mirrors):
            raise ClarificationDecisionIntegrityError(
                "stored clarification answer metadata does not match its payload"
            )
        if resulting is not None:
            cls._validate_next_revision(previous, resulting)
            persisted = db.get(SpecificationRevisionRow, resulting.revision_id)
            if persisted is None or cls._domain_revision(persisted) != resulting:
                raise ClarificationDecisionIntegrityError(
                    "stored clarification answer revision is missing or inconsistent"
                )
        authoritative_id = row.new_revision_id or row.previous_revision_id
        if not cls._revision_reaches_current(db, session, authoritative_id):
            raise ClarificationDecisionIntegrityError(
                "stored clarification answer is not in the current Product State lineage"
            )
        return ClarificationAnswerRecord(
            answer_record_id=row.answer_record_id,
            clarification_plan_id=row.clarification_plan_id,
            session_id=row.session_id,
            plan_content_hash=row.plan_content_hash,
            clarification_id=row.clarification_id,
            previous_revision_id=row.previous_revision_id,
            new_revision_id=row.new_revision_id,
            answer_hash=row.answer_hash,
            result_payload=payload,
            content_hash=row.content_hash,
            created_at=cls._utc(row.created_at),
        )

    @classmethod
    def _continuation_answer_record(cls, db, row, session):
        from jewelai_domain.preservation import contract_hash

        payload = row.result_payload
        if payload.get("content_hash") != contract_hash(
            "jewelai.AnswerResult/3.0.0", {k: v for k, v in payload.items() if k != "content_hash"}
        ):
            raise ClarificationDecisionIntegrityError("Answer3 integrity mismatch")
        cls._validate_release_identity(session, payload)
        try:
            previous = cls._locked_revision(db, row.session_id, row.previous_revision_id)
            resulting = (
                validate_design_revision(payload["resulting_revision"])
                if payload["resulting_revision"] is not None
                else None
            )
            source = payload["source"]
            head = payload["previous_head"]
            message = db.scalar(
                select(MessageRow).where(
                    MessageRow.session_id == row.session_id,
                    MessageRow.message_id == UUID(source["message_id"]),
                )
            )
            source_plan = db.get(ClarificationPlanRow, row.clarification_plan_id)
            plans = db.scalars(
                select(ClarificationPlanRow).where(
                    ClarificationPlanRow.session_id == row.session_id,
                    ClarificationPlanRow.plan_version == "3.0.0",
                )
            ).all()
            emitted = [
                p
                for p in plans
                if p.plan_payload.get("trigger", {}).get("trigger_kind") == "ANSWER"
                and p.plan_payload["trigger"].get("record_id") == str(row.answer_record_id)
            ]
            next_cycle = (
                db.get(EnrichmentCycleRow, emitted[0].enrichment_cycle_id)
                if len(emitted) == 1
                else None
            )
            next_result = _decode_enrichment_payload(payload["next_enrichment_result"])
            oid = db.scalar(
                select(ProjectRow.organization_id).where(
                    ProjectRow.project_id == session.project_id
                )
            )
            valid = (
                row.session_id
                == UUID(payload["session_id"])
                == UUID(payload["context"]["scope"]["session_id"])
                and UUID(payload["context"]["scope"]["organization_id"]) == oid
                and payload["context"]["scope"]["design_id"] == str(previous.design_id)
                and row.answer_record_id
                == UUID(payload["answer_id"])
                == UUID(payload["request"]["answer_id"])
                and row.clarification_plan_id
                == UUID(payload["clarification_plan_id"])
                == UUID(head["plan_id"])
                and source_plan is not None
                and source_plan.session_id == row.session_id
                and source_plan.organization_id == oid
                and source_plan.content_hash
                == row.plan_content_hash
                == payload["plan_content_hash"]
                == head["plan_hash"]
                and source_plan.enrichment_cycle_id == UUID(head["enrichment_cycle_id"])
                and row.clarification_id
                == payload["clarification_id"]
                == payload["request"]["clarification_id"]
                and row.previous_revision_id
                == UUID(payload["previous_revision_id"])
                == UUID(head["revision_id"])
                and row.new_revision_id
                == (UUID(payload["new_revision_id"]) if payload["new_revision_id"] else None)
                and row.answer_hash == payload["answer_hash"] == payload["request_hash"]
                and row.decision == payload["decision"]
                and row.outcome == payload["outcome"]
                and message is not None
                and message.actor == "user"
                and source["kind"] == "message"
                and source["message_id"] == payload["request"]["message_id"]
                and cls._utc(message.created_at)
                == cls._utc(datetime.fromisoformat(source["recorded_at"].replace("Z", "+00:00")))
                and hashlib.sha256(message.content.encode("utf-8")).hexdigest()
                == payload["message_sha256"]
                and next_cycle is not None
                and next_cycle.session_id == row.session_id
                and next_cycle.cycle_number == head["enrichment_cycle_number"] + 1
                and next_cycle.content_hash == next_result.content_hash
                and next_cycle.specification_revision_id
                == (row.new_revision_id or row.previous_revision_id)
                and (
                    row.knowledge_package_id,
                    row.knowledge_artifact_version,
                    row.knowledge_runtime_sha256,
                    row.knowledge_validation_report_sha256,
                )
                == (
                    session.knowledge_package_id,
                    session.knowledge_artifact_version,
                    session.knowledge_runtime_sha256,
                    session.knowledge_validation_report_sha256,
                )
                and row.question_artifact_version
                == payload["question_artifact_version"]
                == session.question_artifact_version
                and row.rules_artifact_version
                == payload["rules_artifact_version"]
                == session.rules_artifact_version
                and row.content_hash == payload["content_hash"]
            )
        except (KeyError, ValueError, TypeError) as exc:
            raise ClarificationDecisionIntegrityError("Answer3 relational data is invalid") from exc
        if not valid:
            raise ClarificationDecisionIntegrityError("Answer3 relational mirrors mismatch")
        cls._validate_f04_snapshot(db, session, next_result, next_cycle.specification_revision_id)
        if row.new_revision_id is not None:
            if resulting is None:
                raise ClarificationDecisionIntegrityError("Answer3 lacks its canonical child")
            cls._validate_next_revision(previous, resulting)
            committed = db.get(SpecificationRevisionRow, row.new_revision_id)
            if committed is None or cls._domain_revision(committed) != resulting:
                raise ClarificationDecisionIntegrityError("Answer3 canonical child mismatch")
        elif resulting is not None:
            raise ClarificationDecisionIntegrityError(
                "Non-applying Answer3 changed canonical state"
            )
        if not cls._revision_reaches_current(
            db, session, row.new_revision_id or row.previous_revision_id
        ):
            raise ClarificationDecisionIntegrityError("Answer3 has no current canonical ancestry")
        return ClarificationAnswerRecord(
            answer_record_id=row.answer_record_id,
            clarification_plan_id=row.clarification_plan_id,
            session_id=row.session_id,
            plan_content_hash=row.plan_content_hash,
            clarification_id=row.clarification_id,
            previous_revision_id=row.previous_revision_id,
            new_revision_id=row.new_revision_id,
            answer_hash=row.answer_hash,
            result_payload=payload,
            content_hash=row.content_hash,
            created_at=cls._utc(row.created_at),
        )

    def _continuation_correction_record(self, db, row, session):
        from jewelai_domain.preservation import contract_hash

        payload = row.result_payload
        if payload.get("content_hash") != contract_hash(
            "jewelai.CorrectionResult/3.0.0",
            {k: v for k, v in payload.items() if k != "content_hash"},
        ):
            raise UserCorrectionIntegrityError("Correction3 integrity mismatch")
        self._validate_release_identity(session, payload)
        try:
            head = payload["previous_head"]
            source = payload["source"]
            previous = self._locked_revision(db, row.session_id, row.previous_revision_id)
            authoritative = validate_design_revision(payload["authoritative_revision"])
            before_cycle = db.get(EnrichmentCycleRow, row.previous_enrichment_cycle_id)
            after_cycle = db.get(EnrichmentCycleRow, row.next_enrichment_cycle_id)
            next_result = _decode_enrichment_payload(payload["next_enrichment_result"])
            message = db.scalar(
                select(MessageRow).where(
                    MessageRow.session_id == row.session_id,
                    MessageRow.message_id == UUID(source["message_id"]),
                )
            )
            scope = payload["context"]["scope"]
            oid = db.scalar(
                select(ProjectRow.organization_id).where(
                    ProjectRow.project_id == session.project_id
                )
            )
            valid = (
                row.session_id == UUID(payload["session_id"]) == UUID(scope["session_id"])
                and UUID(scope["organization_id"]) == oid
                and str(previous.design_id) == scope["design_id"]
                and row.source_kind == source["kind"] == "message"
                and row.source_message_id
                == source["message_id"]
                == payload["request"]["message_id"]
                and row.source_identity_hash
                == self._canonical_hash(dict(kind=source["kind"], message_id=source["message_id"]))
                and message is not None
                and message.actor == "user"
                and row.correction_text
                == payload["source_parse"]["original_text"]
                == message.content
                and self._utc(message.created_at).isoformat()
                == self._utc(
                    datetime.fromisoformat(source["recorded_at"].replace("Z", "+00:00"))
                ).isoformat()
                and hashlib.sha256(message.content.encode("utf-8")).hexdigest()
                == payload["source_message_sha256"]
                and row.previous_revision_id
                == UUID(payload["previous_revision_id"])
                == UUID(head["revision_id"])
                and row.new_revision_id
                == (UUID(payload["new_revision_id"]) if payload["new_revision_id"] else None)
                and row.previous_enrichment_cycle_id
                == UUID(payload["previous_enrichment_cycle_id"])
                == UUID(head["enrichment_cycle_id"])
                and row.next_enrichment_cycle_id == UUID(payload["next_enrichment_cycle_id"])
                and before_cycle is not None
                and before_cycle.session_id == row.session_id
                and before_cycle.cycle_number == head["enrichment_cycle_number"]
                and before_cycle.content_hash == head["enrichment_result_hash"]
                and after_cycle is not None
                and after_cycle.session_id == row.session_id
                and after_cycle.cycle_number
                == before_cycle.cycle_number + 1
                == payload["next_enrichment_cycle_number"]
                and after_cycle.specification_revision_id
                == authoritative.revision_id
                == (row.new_revision_id or row.previous_revision_id)
                and after_cycle.content_hash == next_result.content_hash
                and row.outcome == payload["outcome"]
                and row.reason == payload["reason"]
                and row.semantic_hash == payload["semantic_hash"]
                and row.content_hash == payload["content_hash"]
                and row.dictionary_artifact_version
                == payload["dictionary_artifact_version"]
                == session.dictionary_artifact_version
                and row.prompt_template_artifact_version
                == payload["prompt_template_artifact_version"]
                == session.prompt_artifact_version
                and (
                    row.knowledge_package_id,
                    row.knowledge_artifact_version,
                    row.knowledge_runtime_sha256,
                    row.knowledge_validation_report_sha256,
                )
                == (
                    session.knowledge_package_id,
                    session.knowledge_artifact_version,
                    session.knowledge_runtime_sha256,
                    session.knowledge_validation_report_sha256,
                )
            )
        except (ValueError, TypeError, KeyError) as exc:
            raise UserCorrectionIntegrityError("Correction3 relational data is invalid") from exc
        if not valid:
            raise UserCorrectionIntegrityError("Correction3 relational mirrors mismatch")
        self._enrichment_cycle_record(
            after_cycle, self._knowledge_release_pin(session, db=db), db=db, session=session
        )
        if row.new_revision_id is not None:
            self._validate_next_revision(previous, authoritative)
            committed = db.get(SpecificationRevisionRow, row.new_revision_id)
            if committed is None or self._domain_revision(committed) != authoritative:
                raise UserCorrectionIntegrityError("Correction3 canonical child mismatch")
        elif authoritative != self._domain_revision(previous):
            raise UserCorrectionIntegrityError("Non-applying Correction3 changed canonical state")
        if not self._revision_reaches_current(db, session, authoritative.revision_id):
            raise UserCorrectionIntegrityError("Correction3 has no current canonical ancestry")
        return UserCorrectionRecord(
            correction_record_id=row.correction_record_id,
            session_id=row.session_id,
            source_kind=row.source_kind,
            source_message_id=row.source_message_id,
            previous_revision_id=row.previous_revision_id,
            new_revision_id=row.new_revision_id,
            previous_enrichment_cycle_id=row.previous_enrichment_cycle_id,
            next_enrichment_cycle_id=row.next_enrichment_cycle_id,
            semantic_hash=row.semantic_hash,
            result_payload=payload,
            content_hash=row.content_hash,
            created_at=self._utc(row.created_at),
        )

    def _user_correction_record(
        self,
        db: Session,
        row: UserCorrectionRow,
        session: DesignSessionRow,
    ) -> UserCorrectionRecord:
        if row.result_payload.get("correction_version") == "3.0.0":
            return self._continuation_correction_record(db, row, session)
        payload = self._verified_payload_hash(
            row.result_payload,
            hash_field="content_hash",
            error_type=UserCorrectionIntegrityError,
        )
        self._validate_release_identity(session, payload)
        try:
            previous = self._locked_revision(db, row.session_id, row.previous_revision_id)
            authoritative = validate_design_revision(payload["authoritative_revision"])
            source = payload["source"]
            previous_cycle = db.get(EnrichmentCycleRow, row.previous_enrichment_cycle_id)
            next_cycle = db.get(EnrichmentCycleRow, row.next_enrichment_cycle_id)
            next_enrichment = _decode_enrichment_payload(payload["next_enrichment_result"])
        except (KeyError, TypeError, ValueError, ValidationError) as exc:
            raise UserCorrectionIntegrityError("stored correction result is invalid") from exc
        try:
            source_hash = self._canonical_hash(
                {"kind": source["kind"], "message_id": source["message_id"]}
            )
            mirrors = (
                row.session_id == UUID(payload["session_id"]),
                row.source_kind == source["kind"],
                row.source_message_id == source["message_id"],
                row.source_identity_hash == source_hash,
                row.correction_text == payload["correction_text"],
                row.previous_revision_id == UUID(payload["previous_revision_id"]),
                row.new_revision_id
                == (UUID(payload["new_revision_id"]) if payload["new_revision_id"] else None),
                row.previous_enrichment_cycle_id == UUID(payload["previous_enrichment_cycle_id"]),
                row.outcome == payload["outcome"],
                row.reason == payload["reason"],
                row.semantic_hash == payload["semantic_hash"],
                row.dictionary_artifact_version == payload["dictionary_artifact_version"],
                row.prompt_template_artifact_version == payload["prompt_template_artifact_version"],
                row.content_hash == payload["content_hash"],
            )
        except (KeyError, TypeError, ValueError) as exc:
            raise UserCorrectionIntegrityError("stored correction metadata is invalid") from exc
        if not all(mirrors) or previous_cycle is None or next_cycle is None:
            raise UserCorrectionIntegrityError(
                "stored correction metadata does not match its payload"
            )
        if (
            previous_cycle.session_id != row.session_id
            or previous_cycle.cycle_number != payload["previous_enrichment_cycle_number"]
            or previous_cycle.content_hash != payload["previous_enrichment_content_hash"]
            or next_cycle.session_id != row.session_id
            or next_cycle.cycle_number != previous_cycle.cycle_number + 1
            or next_cycle.cycle_number != payload["next_enrichment_cycle_number"]
            or next_cycle.specification_revision_id != authoritative.revision_id
            or next_cycle.content_hash != next_enrichment.content_hash
        ):
            raise UserCorrectionIntegrityError("stored correction cycle lineage is inconsistent")
        self._enrichment_cycle_record(
            next_cycle, self._knowledge_release_pin(session, db=db), db=db, session=session
        )
        self._validate_prior_answer_lineage(
            db,
            session,
            previous_cycle,
            payload.get("prior_answer_results"),
            row.previous_revision_id,
        )
        if row.new_revision_id is not None:
            self._validate_next_revision(previous, authoritative)
            persisted = db.get(SpecificationRevisionRow, row.new_revision_id)
            if persisted is None or self._domain_revision(persisted) != authoritative:
                raise UserCorrectionIntegrityError(
                    "stored corrected Product State revision is missing or inconsistent"
                )
        elif authoritative.revision_id != previous.revision_id:
            raise UserCorrectionIntegrityError(
                "non-mutating correction does not preserve the previous revision"
            )
        if not self._revision_reaches_current(db, session, authoritative.revision_id):
            raise UserCorrectionIntegrityError(
                "stored correction is not in the current Product State lineage"
            )
        return UserCorrectionRecord(
            correction_record_id=row.correction_record_id,
            session_id=row.session_id,
            source_kind=row.source_kind,
            source_message_id=row.source_message_id,
            previous_revision_id=row.previous_revision_id,
            new_revision_id=row.new_revision_id,
            previous_enrichment_cycle_id=row.previous_enrichment_cycle_id,
            next_enrichment_cycle_id=row.next_enrichment_cycle_id,
            semantic_hash=row.semantic_hash,
            result_payload=payload,
            content_hash=row.content_hash,
            created_at=self._utc(row.created_at),
        )

    @staticmethod
    def _revision_reaches_current(
        db: Session,
        session: DesignSessionRow,
        ancestor_revision_id: UUID,
    ) -> bool:
        cursor = session.current_revision_id
        seen: set[UUID] = set()
        while cursor not in seen:
            if cursor == ancestor_revision_id:
                return True
            seen.add(cursor)
            row = db.scalar(
                select(SpecificationRevisionRow).where(
                    SpecificationRevisionRow.session_id == session.session_id,
                    SpecificationRevisionRow.revision_id == cursor,
                )
            )
            if row is None or row.parent_revision_id is None:
                return False
            cursor = row.parent_revision_id
        return False

    @classmethod
    def _validate_prior_answer_lineage(
        cls,
        db: Session,
        session: DesignSessionRow,
        previous_cycle: EnrichmentCycleRow,
        answers: object,
        expected_revision_id: UUID,
    ) -> None:
        if not isinstance(answers, list) or not all(isinstance(item, dict) for item in answers):
            raise UserCorrectionIntegrityError("correction clarification lineage is invalid")
        cursor = previous_cycle.specification_revision_id
        try:
            for answer in answers:
                if UUID(answer["previous_revision_id"]) != cursor:
                    raise UserCorrectionIntegrityError(
                        "correction clarification lineage is not contiguous"
                    )
                row = db.scalar(
                    select(ClarificationAnswerRow)
                    .where(
                        ClarificationAnswerRow.session_id == session.session_id,
                        ClarificationAnswerRow.content_hash == answer["content_hash"],
                    )
                    .limit(1)
                )
                if row is None or row.result_payload != answer:
                    raise UserCorrectionIntegrityError(
                        "correction references a clarification decision not committed in session"
                    )
                cls._clarification_answer_record(db, row, session)
                if answer["new_revision_id"] is not None:
                    cursor = UUID(answer["new_revision_id"])
        except (KeyError, TypeError, ValueError) as exc:
            raise UserCorrectionIntegrityError(
                "correction clarification lineage is invalid"
            ) from exc
        if cursor != expected_revision_id:
            raise UserCorrectionIntegrityError(
                "correction clarification decisions do not reach its previous revision"
            )

    @staticmethod
    def _generation_row(run: GenerationRun) -> GenerationRunRow:
        return GenerationRunRow(
            generation_run_id=run.generation_run_id,
            session_id=run.session_id,
            prompt_revision_id=run.prompt_revision_id,
            prompt_content_hash=run.prompt_content_hash,
            profile_id=run.profile_id,
            profile_version=run.profile_version,
            provider=run.provider,
            model=run.model,
            configuration=run.configuration.model_dump(mode="json"),
            status=run.status.value,
            attempt=run.attempt,
            parent_generation_run_id=run.parent_generation_run_id,
            provider_request_id=None,
            result_payload=None,
            error_code=None,
            error_detail=None,
            created_at=run.created_at,
            started_at=None,
            completed_at=None,
        )

    def _add_generation_run(
        self, db: Session, run: GenerationRun, organization_id: UUID
    ) -> tuple[DesignSessionRow, GenerationRunRow]:
        if run.status is not GenerationStatus.PENDING:
            raise ValueError("A new generation run must be pending")
        if run.attempt != 1 or run.parent_generation_run_id is not None:
            raise ValueError("Generation Run v1 creates only initial attempt-1 runs")
        session = db.scalar(
            self._scoped_session_query(run.session_id, organization_id).with_for_update()
        )
        if session is None:
            raise OwnershipMismatchError("Session not found in organization scope")
        prompt = db.scalar(
            select(PromptRevisionRow).where(
                PromptRevisionRow.prompt_revision_id == run.prompt_revision_id,
                PromptRevisionRow.session_id == run.session_id,
            )
        )
        if prompt is None:
            raise OwnershipMismatchError(
                "Prompt revision does not belong to generation run session"
            )
        compiled = self._compiled_prompt(prompt)
        if compiled.content_hash != run.prompt_content_hash:
            raise ValueError("Generation run prompt hash does not match prompt revision")
        row = self._generation_row(run)
        db.add(row)
        return session, row

    @staticmethod
    def _generation_run(row: GenerationRunRow) -> GenerationRun:
        return GenerationRun(
            generation_run_id=row.generation_run_id,
            session_id=row.session_id,
            prompt_revision_id=row.prompt_revision_id,
            prompt_content_hash=row.prompt_content_hash,
            profile_id=row.profile_id,
            profile_version=row.profile_version,
            provider=row.provider,
            model=row.model,
            configuration=row.configuration,
            status=row.status,
            attempt=row.attempt,
            parent_generation_run_id=row.parent_generation_run_id,
            result=row.result_payload,
            error_code=row.error_code,
            error_detail=row.error_detail,
            created_at=PersistenceRepository._utc(row.created_at),
            started_at=(
                PersistenceRepository._utc(row.started_at) if row.started_at is not None else None
            ),
            completed_at=(
                PersistenceRepository._utc(row.completed_at)
                if row.completed_at is not None
                else None
            ),
        )

    @staticmethod
    def _asset_row(asset: Asset) -> AssetRow:
        return AssetRow(
            asset_id=asset.asset_id,
            organization_id=asset.organization_id,
            project_id=asset.project_id,
            session_id=asset.session_id,
            kind=asset.kind.value,
            status=asset.status.value,
            object_key=asset.object_key,
            content_type=asset.content_type.value,
            content_hash=asset.content_hash,
            byte_size=asset.byte_size,
            generation_run_id=asset.generation_run_id,
            generation_output_ordinal=asset.generation_output_ordinal,
            provider_output_id=asset.provider_output_id,
            parent_asset_id=asset.parent_asset_id,
            created_at=asset.created_at,
            ready_at=asset.ready_at,
            failed_at=asset.failed_at,
            error_code=asset.error_code.value if asset.error_code is not None else None,
            error_detail=asset.error_detail,
        )

    @staticmethod
    def _asset(row: AssetRow) -> Asset:
        return Asset(
            asset_id=row.asset_id,
            organization_id=row.organization_id,
            project_id=row.project_id,
            session_id=row.session_id,
            kind=row.kind,
            status=row.status,
            object_key=row.object_key,
            content_type=row.content_type,
            content_hash=row.content_hash,
            byte_size=row.byte_size,
            generation_run_id=row.generation_run_id,
            generation_output_ordinal=row.generation_output_ordinal,
            provider_output_id=row.provider_output_id,
            parent_asset_id=row.parent_asset_id,
            created_at=PersistenceRepository._utc(row.created_at),
            ready_at=(PersistenceRepository._utc(row.ready_at) if row.ready_at else None),
            failed_at=(PersistenceRepository._utc(row.failed_at) if row.failed_at else None),
            error_code=row.error_code,
            error_detail=row.error_detail,
        )

    @staticmethod
    def _utc(value: datetime) -> datetime:
        return value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)

    def _running_generation_row(
        self,
        db: Session,
        session_id: UUID,
        generation_run_id: UUID,
        organization_id: UUID,
    ) -> GenerationRunRow:
        row = db.scalar(
            select(GenerationRunRow)
            .where(
                GenerationRunRow.generation_run_id == generation_run_id,
                GenerationRunRow.session_id == session_id,
                GenerationRunRow.session_id.in_(self._scoped_session_ids(organization_id)),
            )
            .with_for_update()
        )
        if row is None:
            raise OwnershipMismatchError("Generation run not found in organization scope")
        if row.status != GenerationStatus.RUNNING.value:
            raise GenerationStateConflictError(
                f"Generation run cannot complete from {row.status} status"
            )
        return row

    def _pending_asset_row(self, db: Session, asset_id: UUID, organization_id: UUID) -> AssetRow:
        row = db.scalar(
            select(AssetRow)
            .where(
                AssetRow.asset_id == asset_id,
                AssetRow.organization_id == organization_id,
                AssetRow.session_id.in_(self._scoped_session_ids(organization_id)),
            )
            .with_for_update()
        )
        if row is None:
            raise OwnershipMismatchError("Asset not found in organization scope")
        if row.status != AssetStatus.PENDING.value:
            raise AssetConflictError(f"Asset cannot transition from {row.status} status")
        return row

    def _list_generation_asset_maintenance_candidates(
        self,
        *,
        status: GenerationStatus,
        cutoff: datetime,
        progress_column,
        batch_size: int,
    ) -> tuple[GenerationAssetMaintenanceCandidate, ...]:
        if isinstance(batch_size, bool) or not 1 <= batch_size <= 100:
            raise ValueError("batch_size must be between 1 and 100")
        with self._session_factory() as db:
            rows = db.execute(
                select(GenerationRunRow, ProjectRow.organization_id, ProjectRow.project_id)
                .join(DesignSessionRow, DesignSessionRow.session_id == GenerationRunRow.session_id)
                .join(ProjectRow, ProjectRow.project_id == DesignSessionRow.project_id)
                .where(
                    GenerationRunRow.status == status.value,
                    GenerationRunRow.completed_at.is_not(None),
                    GenerationRunRow.completed_at <= cutoff,
                    progress_column.is_(None),
                )
                .order_by(GenerationRunRow.completed_at, GenerationRunRow.generation_run_id)
                .limit(batch_size)
            ).all()
            return tuple(
                GenerationAssetMaintenanceCandidate(
                    run=self._generation_run(run_row),
                    organization_id=organization_id,
                    project_id=project_id,
                )
                for run_row, organization_id, project_id in rows
            )

    @staticmethod
    def _scoped_session_ids(organization_id: UUID):
        return (
            select(DesignSessionRow.session_id)
            .join(ProjectRow, ProjectRow.project_id == DesignSessionRow.project_id)
            .where(
                ProjectRow.organization_id == organization_id, DesignSessionRow.deleted_at.is_(None)
            )
        )

    @staticmethod
    def _scoped_session_query(session_id: UUID, organization_id: UUID, *, include_deleted=False):
        query = (
            select(DesignSessionRow)
            .join(ProjectRow, ProjectRow.project_id == DesignSessionRow.project_id)
            .where(
                DesignSessionRow.session_id == session_id,
                ProjectRow.organization_id == organization_id,
            )
        )
        return query if include_deleted else query.where(DesignSessionRow.deleted_at.is_(None))
