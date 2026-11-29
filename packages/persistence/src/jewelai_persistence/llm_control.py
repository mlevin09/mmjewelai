"""Environment-wide CAS, audit and admission leases. No network in transactions."""

from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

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

    def _audit(self, db, row, outcome, previous=None):
        db.add(
            A(
                audit_id=uuid4(),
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

    @contextmanager
    def admission(self, registry_hash):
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
            if lease:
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
