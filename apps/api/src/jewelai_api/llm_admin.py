"""Platform-authorized control service and per-turn selection/admission boundary."""

from jewelai_persistence.llm_control import ControlConflict, ControlUnavailable, LlmControlStore
from sqlalchemy.exc import SQLAlchemyError

from .conversation_profiles import compose_conversation_model, describe_registry, select_profile
from .conversation_qwen import ConversationProviderError
from .llm_controller import ControllerLoadFailed, expected_identity
from .llm_fixed import FixedTransportOutcome


class LeasedModel:
    def __init__(self, model, store, lease, registry_hash, controller=None, *, outcome=None):
        self.model, self.store, self.lease, self.registry_hash = model, store, lease, registry_hash
        self.config = model.config
        self.controller = controller
        self.outcome = outcome
        if hasattr(model, "bind_runtime"):
            row = store.read()
            model.bind_runtime(store.environment, row["fence"], registry_hash)

    def sampling_snapshot(self):
        return self.model.sampling_snapshot() if hasattr(self.model, "sampling_snapshot") else None

    def _verified(self):
        if not self.store.valid(self.lease, self.registry_hash):
            return False
        if self.controller is not None:
            try:
                return self.controller.inspect() == expected_identity(self.config)
            except Exception:
                return False
        return True

    def _call(self, method, context, **kwargs):
        if (self.outcome is not None and not self.outcome.settled) or not self._verified():
            raise ConversationProviderError("runtime_fenced")
        result = getattr(self.model, method)(context, **kwargs)
        if not self._verified():
            raise ConversationProviderError("runtime_fenced")
        return result

    def interpret(self, context):
        return self._call("interpret", context)

    def draft_reply(self, context):
        return self._call("draft_reply", context)

    def rewrite_reply(self, context, *, feedback):
        return self._call("rewrite_reply", context, feedback=feedback)


class LlmAdminControl:
    def __init__(
        self,
        factory,
        environment,
        registry,
        controller=None,
        *,
        model_factory=compose_conversation_model,
        fixed=None,
        initialize_authority=True,
    ):
        self.registry, self.controller, self.model_factory = registry, controller, model_factory
        self.description = describe_registry(registry, "disabled")
        self.has_local = bool(self.description["profiles"])
        self.fixed = fixed
        self.fixed_profile = fixed.config.profile_id if fixed else None
        self.hash = fixed.binding_hash if fixed else self.description["configuration_sha256"]
        self.store = LlmControlStore(factory, environment)
        self.available = True
        try:
            if not fixed and initialize_authority:
                self.store.initialize(self.hash)
        except (ControlUnavailable, SQLAlchemyError):
            self.available = False  # Missing migration: unrelated Studio stays usable.

    def _read(self):
        if not self.available:
            raise ControlUnavailable("control_storage_unavailable")
        return self.store.read()

    def configured(self):
        try:
            r = self._read()
            return (
                r["state"] == "ready"
                and r["registry_hash"] == self.hash
                and (self.fixed is None or r["serving"] == self.fixed_profile)
            )
        except (ControlUnavailable, SQLAlchemyError):
            return False

    def snapshot(self):
        row = self._read()
        observed = None
        if self.controller:
            try:
                observed = self.controller.inspect()
            except Exception:
                pass  # No raw exception/response disclosure.
        profiles = []
        for p in self.description["profiles"]:
            status = "unknown"
            if observed and observed.get("exclusive") is True and observed.get("quiesced") is True:
                if observed.get("profile_id") is None:
                    status = "stopped"
                elif (
                    row["state"] == "ready"
                    and row["registry_hash"] == self.hash
                    and row["serving"] == observed.get("profile_id")
                ):
                    cfg = select_profile(self.registry, row["serving"])
                    if observed == expected_identity(cfg):
                        status = "running" if p["profile_id"] == row["serving"] else "stopped"
            profiles.append({**p, "status": status})
        # A slow observation cannot advertise the previous route after a concurrent CAS.
        latest = self._read()
        if latest["revision"] != row["revision"]:
            row = latest
            profiles = [{**p, "status": "unknown"} for p in profiles]
        serving = next((p for p in profiles if p["status"] == "running"), None)
        selected = next((p for p in profiles if p["profile_id"] == row["selected"]), None)
        return dict(
            revision=str(row["revision"]),
            active_profile=row["selected"] or "disabled",
            switching=row["state"] == "switching",
            profiles=profiles,
            selected_provider=selected["provider"] if selected else None,
            selected_model=selected["model"] if selected else None,
            requested_profile=row["requested"] if row["state"] == "switching" else None,
            serving_profile=serving["profile_id"] if serving else None,
            serving_provider=serving["provider"] if serving else None,
            serving_model=serving["model"] if serving else None,
            verification=("local_controller_identity" if serving else "unverified"),
        )

    def activate(self, profile, revision, operator):
        if self.fixed:
            raise ControlUnavailable("fixed_profile_has_no_switch_authority")
        selected = None if profile == "disabled" else profile
        self._read()
        try:
            if selected:
                select_profile(self.registry, selected)
            if self.has_local and self.controller is None:
                raise ControlUnavailable("controller_unconfigured")
            self.store.begin(selected, revision, self.hash, operator)
        except (ValueError, ControlUnavailable) as exc:
            code = (
                "conflicting_revision"
                if isinstance(exc, ControlConflict)
                else "control_unavailable"
                if isinstance(exc, ControlUnavailable)
                else "profile_rejected"
            )
            known = (
                selected
                if selected in {p["profile_id"] for p in self.description["profiles"]}
                else None
            )
            self.store.rejected(operator, known, code)
            raise
        self.advance()
        return self.snapshot()

    def advance(self):
        if self.fixed or not self.available or (self.has_local and self.controller is None):
            return
        transition = self.store.claim(self.hash)
        if not transition:
            return
        try:
            cfg = (
                select_profile(self.registry, transition["requested"])
                if transition["requested"]
                else None
            )
        except ValueError:
            self.store.finish(transition, False, "profile_revalidation_failed")
            return
        if cfg is None:
            # The DB fence has already closed admissions and drained live leases.
            # Disabling still MUST stop/attest the physical local slot.
            try:
                if self.controller is not None:
                    stopped = self.controller.apply(
                        self.store.environment,
                        transition["fence"],
                        str(transition["transition_id"]),
                        None,
                        self.hash,
                    )
                    if stopped != dict(profile_id=None, exclusive=True, quiesced=True):
                        raise ControlUnavailable("local_quiescence_unverified")
            except Exception:
                self.store.finish(transition, False, "controller_reconciliation_required")
                return
            self.store.finish(transition, True)
            return
        try:
            result = self.controller.apply(
                self.store.environment,
                transition["fence"],
                str(transition["transition_id"]),
                transition["requested"],
                self.hash,
            )
            cfg = (
                select_profile(self.registry, transition["requested"])
                if transition["requested"]
                else None
            )
            expected = (
                expected_identity(cfg)
                if cfg
                else dict(profile_id=None, exclusive=True, quiesced=True)
            )
            if result != expected:
                raise ControlUnavailable("controller_identity_mismatch")
        except ControllerLoadFailed:
            self.store.finish(transition, False, "model_load_failed", stopped=True)
            return
        except Exception:
            self.store.finish(transition, False, "controller_reconciliation_required")
            return
        self.store.finish(transition, True)

    def run_turn(self, service, sid, oid, request, execute):
        # Immutable delivered replay is independent of current control storage/runtime.
        from jewelai_persistence import NotFoundError

        try:
            existing = service.repository.get_initial_conversation_turn(sid, oid)
        except NotFoundError:
            existing = None
        if existing and existing.get("reply") is not None:
            return execute(service, sid, oid, request, None)
        outcome = FixedTransportOutcome() if self.fixed else None
        with self.store.admission(
            self.hash,
            fixed_profile=self.fixed_profile,
            can_release_fixed=outcome.can_release if outcome else None,
        ) as (profile, lease):
            model = None
            if profile:
                config = select_profile(self.registry, profile)
                adapter = self.fixed.adapter(outcome) if self.fixed else self.model_factory(config)
                if adapter.config != config:
                    raise ControlUnavailable("adapter_identity_mismatch")
                model = LeasedModel(
                    adapter,
                    self.store,
                    lease,
                    self.hash,
                    self.controller,
                    outcome=outcome,
                )
            elif existing and existing["input"]["model_runtime"].get("model") is not None:
                from jewelai_persistence import StaleRevisionError

                raise StaleRevisionError("Pending turn requires original runtime")
            try:
                return execute(service, sid, oid, request, model)
            finally:
                if model and hasattr(model.model, "close"):
                    model.model.close()

    def run_clarification(self, rounds, sid, oid, request):
        """ST-02 admission uses the same fenced runtime, never first-turn replay exemption."""
        outcome = FixedTransportOutcome() if self.fixed else None
        with self.store.admission(
            self.hash,
            fixed_profile=self.fixed_profile,
            can_release_fixed=outcome.can_release if outcome else None,
        ) as (profile, lease):
            model = None
            if profile:
                config = select_profile(self.registry, profile)
                adapter = self.fixed.adapter(outcome) if self.fixed else self.model_factory(config)
                if adapter.config != config:
                    raise ControlUnavailable("adapter_identity_mismatch")
                model = LeasedModel(
                    adapter, self.store, lease, self.hash, self.controller, outcome=outcome
                )
            try:
                return rounds.post(sid, oid, request, model)
            finally:
                if model and hasattr(model.model, "close"):
                    model.model.close()


def guard_clarification_startup_model(factory, environment):
    """A new ST-02 model call cannot use the immutable ST-01 replay exception."""
    from jewelai_persistence.models import LlmEnvironmentRow
    from sqlalchemy import inspect

    with factory() as db:
        if (
            inspect(db.get_bind()).has_table("llm_environment")
            and db.get(LlmEnvironmentRow, environment) is not None
        ):
            raise ControlUnavailable("startup_model_fenced")


def guard_startup_model(factory, environment, service, sid, oid):
    """A configured legacy instance cannot bypass an established shared control row.

    Missing additive tables are compatible ONLY while control has never been enabled.
    Connection/storage failures are never evidence of an absent control authority.
    Immutable delivered replay remains independent of selection.
    """
    from jewelai_persistence import NotFoundError
    from jewelai_persistence.models import LlmEnvironmentRow
    from sqlalchemy import inspect

    try:
        receipt = service.repository.get_initial_conversation_turn(sid, oid)
    except NotFoundError:
        receipt = None
    if receipt and receipt.get("reply") is not None:
        return
    with factory() as db:
        if not inspect(db.get_bind()).has_table("llm_environment"):
            return
        if db.get(LlmEnvironmentRow, environment) is not None:
            raise ControlUnavailable("startup_model_fenced")
