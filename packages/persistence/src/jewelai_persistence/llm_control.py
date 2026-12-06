"""Environment-wide CAS, audit and admission leases. No network in transactions."""

from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from hashlib import sha256
from uuid import NAMESPACE_URL, UUID, uuid4, uuid5

from sqlalchemy import delete, select, update
from sqlalchemy.exc import IntegrityError

from .models import LlmActivationAuditRow as A
from .models import LlmEnvironmentRow as E
from .models import LlmInferenceLeaseRow as L


class ControlConflict(ValueError):
    pass


class ControlUnavailable(RuntimeError):
    pass


def now():
    return datetime.now(UTC)


class LlmControlStore:
    def __init__(self, factory, environment):
        self.factory, self.environment = factory, environment

    def initialize(self, registry_hash):
        # Explicit controlled-mode bootstrap: always disabled, never startup-active.
        try:
            with self.factory.begin() as db:
                if db.get(E, self.environment) is None:
                    db.add(
                        E(
                            environment=self.environment,
                            revision=uuid4(),
                            registry_hash=registry_hash,
                            state="disabled",
                            fence=0,
                            updated_at=now(),
                        )
                    )
        except IntegrityError:
            pass  # Another instance initialized the same unique environment.
        return self.read()

    def read(self):
        with self.factory() as db:
            row = db.get(E, self.environment)
            if row is None:
                raise ControlUnavailable("control_uninitialized")
            return {c.name: getattr(row, c.name) for c in E.__table__.columns}

    def _audit(self, db, row, outcome, previous=None, *, audit_id=None):
        db.add(
            A(
                audit_id=audit_id or uuid4(),
                environment=self.environment,
                operator_id=row.operator_id,
                previous=previous,
                requested=row.requested,
                transition_id=row.transition_id,
                revision=row.revision,
                outcome=outcome,
                failure=row.failure,
                created_at=now(),
            )
        )

    def rejected(self, operator, profile, code):
        with self.factory.begin() as db:
            row = db.get(E, self.environment)
            if row is None:
                raise ControlUnavailable("control_uninitialized")
            db.add(
                A(
                    audit_id=uuid4(),
                    environment=self.environment,
                    operator_id=operator,
                    previous=row.selected,
                    requested=profile,
                    transition_id=None,
                    revision=row.revision,
                    outcome="rejected",
                    failure=code,
                    created_at=now(),
                )
            )

    def begin(self, profile, revision, registry_hash, operator):
        with self.factory.begin() as db:
            row = db.scalar(select(E).where(E.environment == self.environment).with_for_update())
            if row is None:
                raise ControlUnavailable("control_uninitialized")
            if row.registry_hash != registry_hash:
                raise ControlUnavailable("registry_mismatch")
            # Same transition may be polled/retried, even with its original revision.
            if row.state == "switching":
                if (
                    row.requested != profile
                    or row.operator_id != operator
                    or revision not in {str(row.revision), str(row.request_revision)}
                    or row.registry_hash != registry_hash
                ):
                    raise ControlConflict("transition_in_progress")
                return
            if str(row.revision) != revision:
                raise ControlConflict("stale_revision")
            old, token = row.serving, uuid4()
            changed = db.execute(
                update(E)
                .where(E.environment == self.environment, E.revision == row.revision)
                .values(
                    request_revision=UUID(revision),
                    state="switching",
                    requested=profile,
                    revision=token,
                    transition_id=uuid4(),
                    registry_hash=registry_hash,
                    operator_id=operator,
                    fence=row.fence + 1,
                    claim=None,
                    claim_until=None,
                    failure=None,
                    updated_at=now(),
                )
            )
            if changed.rowcount != 1:
                raise ControlConflict("stale_revision")
            db.expire(row)
            self._audit(db, row, "requested", old)

    def claim(self, registry_hash):
        with self.factory.begin() as db:
            row = db.scalar(select(E).where(E.environment == self.environment).with_for_update())
            if row is None or row.state != "switching" or row.registry_hash != registry_hash:
                return None
            t = now()
            if row.claim_until is not None and row.claim_until.replace(tzinfo=UTC) > t:
                return None
            live = db.scalar(
                select(L.lease_id)
                .where(L.environment == self.environment, L.expires_at > t)
                .limit(1)
            )
            if live is not None:
                return None
            token = uuid4()
            count = db.execute(
                update(E)
                .where(
                    E.environment == self.environment,
                    E.revision == row.revision,
                    E.claim == row.claim,
                )
                .values(claim=token, claim_until=t + timedelta(seconds=30))
            ).rowcount
            if count != 1:
                return None
            db.expire(row)
            return {c.name: getattr(row, c.name) for c in E.__table__.columns}

    def finish(self, transition, success, failure=None, *, stopped=False):
        with self.factory.begin() as db:
            row = db.scalar(select(E).where(E.environment == self.environment).with_for_update())
            if row is None or row.state != "switching" or row.claim != transition["claim"]:
                return False
            # Only verified controller quiescence/readiness can clear expired leases.
            if not success and not stopped:
                row.failure = failure
                row.claim_until = now() + timedelta(seconds=30)
                self._audit(db, row, "reconciliation_required", row.serving)
                return False
            old = row.serving
            row.selected = row.requested if success else None
            row.serving = row.selected
            row.state = ("ready" if row.requested else "disabled") if success else "failed"
            row.revision = uuid4()
            row.claim = None
            row.claim_until = None
            row.failure = failure
            row.updated_at = now()
            db.execute(delete(L).where(L.environment == self.environment))
            self._audit(db, row, row.state, old)
            return True

    @staticmethod
    def fixed_transition_hash(transition_id, target_hash):
        return sha256(f"fixed-qwen-handoff/v1:{transition_id}:{target_hash}".encode()).hexdigest()

    @staticmethod
    def _fixed_credential_reservation(version):
        return uuid5(NAMESPACE_URL, f"jewelai:preprod:fixed-qwen-bearer:{version}")

    @staticmethod
    def _fixed_receipt_ack(receipt_sha256):
        return uuid5(NAMESPACE_URL, f"jewelai:preprod:fixed-fence-receipt:{receipt_sha256}")

    def begin_fixed_handoff(
        self,
        *,
        revision,
        source_hash,
        target_hash,
        target_profile,
        operator,
        transition_id,
        credential_version=None,
        receipt_sha256=None,
        retired_profile=None,
    ):
        """Fence the existing authority for one protected release operation."""
        with self.factory.begin() as db:
            row = db.scalar(select(E).where(E.environment == self.environment).with_for_update())
            if row is None or row.registry_hash != source_hash or row.revision != revision:
                raise ControlConflict("stale_fixed_authority")
            retiring = retired_profile is not None
            expected = "disabled" if target_profile is not None and not retiring else "ready"
            if (
                self.environment != "preprod"
                or row.state != expected
                or row.claim is not None
                or row.selected != row.serving
                or (row.serving is None) != (expected == "disabled")
            ):
                raise ControlUnavailable("fixed_handoff_unavailable")
            if retiring:
                prior_ready = db.scalars(
                    select(A)
                    .where(
                        A.environment == self.environment,
                        A.revision == row.revision,
                        A.transition_id == row.transition_id,
                        A.requested == retired_profile,
                        A.outcome == "ready",
                    )
                    .limit(2)
                ).all()
                leases = select(L.lease_id).where(L.environment == self.environment)
                if (
                    target_profile is None
                    or target_profile == retired_profile
                    or target_hash == source_hash
                    or row.serving != retired_profile
                    or row.transition_id is None
                    or len(prior_ready) != 1
                    or receipt_sha256 is None
                    or db.scalar(leases.limit(1)) is not None
                ):
                    raise ControlUnavailable("legacy_fixed_source_not_retired")
            if (
                db.scalar(
                    select(A.audit_id)
                    .where(
                        A.environment == self.environment,
                        A.transition_id == transition_id,
                        A.outcome == "fixed_handoff_fenced",
                    )
                    .limit(1)
                )
                is not None
            ):
                raise ControlConflict("fixed_transition_reused")
            audit_id = None
            if target_profile is not None:
                if credential_version is None:
                    raise ControlUnavailable("fixed_credential_version_required")
                audit_id = self._fixed_credential_reservation(credential_version)
                if db.get(A, audit_id) is not None:
                    raise ControlConflict("fixed_credential_version_reused")
            old = row.serving
            row.request_revision = row.revision
            row.revision = uuid4()
            row.registry_hash = self.fixed_transition_hash(transition_id, target_hash)
            row.state = "switching"
            row.requested = target_profile
            row.operator_id = operator
            row.transition_id = transition_id
            row.fence += 1
            row.failure = None
            row.updated_at = now()
            self._audit(db, row, "fixed_handoff_fenced", old, audit_id=audit_id)
            if receipt_sha256 is not None:
                self._audit(
                    db,
                    row,
                    "fixed_fence_receipt",
                    old,
                    audit_id=self._fixed_receipt_ack(receipt_sha256),
                )
            return row.revision, row.fence

    def recover_fixed_handoff(
        self,
        *,
        revision,
        target_hash,
        target_profile,
        operator,
        transition_id,
        credential_version,
        receipt_sha256,
        retired_profile=None,
    ):
        """Return the committed acknowledgement while this exact handoff still owns the fence."""
        if self.environment != "preprod" or credential_version is None:
            raise ControlConflict("unverified_fixed_acknowledgement")
        with self.factory.begin() as db:
            row = db.scalar(select(E).where(E.environment == self.environment).with_for_update())
            if (
                row is None
                or row.state != "switching"
                or row.request_revision != revision
                or row.registry_hash != self.fixed_transition_hash(transition_id, target_hash)
                or row.requested != target_profile
                or row.operator_id != operator
                or row.transition_id != transition_id
                or row.claim is not None
                or row.failure is not None
                or row.selected != row.serving
                or (retired_profile is not None and target_profile is None)
                or (target_profile is None and row.serving is None)
                or (target_profile is not None and row.serving != retired_profile)
            ):
                raise ControlConflict("stale_fixed_transition")

            history = list(
                db.scalars(
                    select(A)
                    .where(
                        A.environment == self.environment,
                        A.transition_id == transition_id,
                        A.outcome.in_(("fixed_handoff_fenced", "fixed_fence_receipt")),
                    )
                    .limit(3)
                )
            )
            if len(history) != 2 or any(
                (entry.revision, entry.operator_id, entry.previous, entry.requested, entry.failure)
                != (row.revision, operator, row.serving, target_profile, None)
                for entry in history
            ):
                raise ControlConflict("unverified_fixed_acknowledgement")
            identities = {entry.outcome: entry.audit_id for entry in history}
            if "fixed_handoff_fenced" not in identities or identities.get(
                "fixed_fence_receipt"
            ) != self._fixed_receipt_ack(receipt_sha256):
                raise ControlConflict("unverified_fixed_acknowledgement")

            reservation_id = self._fixed_credential_reservation(credential_version)
            if target_profile is not None:
                if identities["fixed_handoff_fenced"] != reservation_id:
                    raise ControlConflict("unverified_fixed_credential_reservation")
            else:
                reservation = db.get(A, reservation_id)
                prior_ready = list(
                    db.scalars(
                        select(A)
                        .where(
                            A.environment == self.environment,
                            A.revision == revision,
                            A.outcome == "fixed_ready",
                        )
                        .limit(2)
                    )
                )
                if (
                    reservation is None
                    or reservation.environment != self.environment
                    or reservation.outcome != "fixed_handoff_fenced"
                    or reservation.requested != row.serving
                    or len(prior_ready) != 1
                    or prior_ready[0].transition_id != reservation.transition_id
                    or prior_ready[0].requested != row.serving
                ):
                    raise ControlConflict("unverified_fixed_credential_reservation")
            return row.revision, row.fence

    def finish_fixed_handoff(
        self, *, revision, fence, transition_id, target_hash, target_profile, operator, quiesced
    ):
        """Commit only after the protected release verifies physical drain and readiness."""
        if self.environment != "preprod" or quiesced is not True:
            raise ControlUnavailable("fixed_quiescence_unverified")
        with self.factory.begin() as db:
            row = db.scalar(select(E).where(E.environment == self.environment).with_for_update())
            if (
                row is None
                or row.state != "switching"
                or row.registry_hash != self.fixed_transition_hash(transition_id, target_hash)
                or row.revision != revision
                or row.transition_id != transition_id
                or row.operator_id != operator
                or row.fence != fence
                or row.requested != target_profile
                or row.claim is not None
            ):
                raise ControlConflict("stale_fixed_transition")
            leases = select(L.lease_id).where(L.environment == self.environment)
            if db.scalar(leases.where(L.expires_at > now()).limit(1)) is not None:
                raise ControlUnavailable("fixed_live_leases")
            old = row.serving
            row.registry_hash = target_hash
            row.selected = row.serving = target_profile
            row.state = "ready" if target_profile else "disabled"
            row.revision = uuid4()
            row.updated_at = now()
            db.execute(delete(L).where(L.environment == self.environment))
            self._audit(db, row, "fixed_ready" if target_profile else "fixed_rollback", old)
            return row.revision

    @contextmanager
    def admission(self, registry_hash, *, fixed_profile=None, can_release_fixed=None):
        lease = None
        with self.factory.begin() as db:
            row = db.scalar(select(E).where(E.environment == self.environment).with_for_update())
            if (
                row is None
                or row.registry_hash != registry_hash
                or row.state not in {"ready", "disabled"}
            ):
                raise ControlUnavailable("inference_fenced")
            if (
                db.execute(
                    update(E)
                    .where(
                        E.environment == self.environment,
                        E.revision == row.revision,
                        E.state == row.state,
                    )
                    .values(updated_at=row.updated_at)
                ).rowcount
                != 1
            ):
                raise ControlUnavailable("inference_fenced")
            profile = row.serving
            if fixed_profile is not None and (
                row.state != "ready"
                or profile != fixed_profile
                or db.scalar(select(L.lease_id).where(L.environment == self.environment).limit(1))
                is not None
            ):
                # An expired lease still represents uncertain physical work.
                raise ControlUnavailable("fixed_inference_fenced")
            if profile:
                lease = uuid4()
                db.add(
                    L(
                        lease_id=lease,
                        environment=self.environment,
                        profile_id=profile,
                        fence=row.fence,
                        expires_at=now() + timedelta(seconds=600),
                    )
                )
        try:
            yield profile, lease
        finally:
            if lease and (
                fixed_profile is None or (can_release_fixed is not None and can_release_fixed())
            ):
                with self.factory.begin() as db:
                    db.execute(delete(L).where(L.lease_id == lease))

    def valid(self, lease, registry_hash):
        with self.factory() as db:
            lease_row = db.get(L, lease)
            r = db.get(E, self.environment)
            return bool(
                lease_row
                and r
                and r.state == "ready"
                and r.registry_hash == registry_hash
                and r.fence == lease_row.fence
                and r.serving == lease_row.profile_id
                and lease_row.expires_at.replace(tzinfo=UTC) > now()
            )
