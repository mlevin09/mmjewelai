# ADR 0049 — Environment-wide single-active conversational runtime control

Status: Owner-approved implementation; shared activation and deployment NOT authorized.
Date: 2026-11-29. Issue191, DraftPR192; frontendPR200 stays independently owned.

## Context and decision

The Owner approved the control-contract package in
[the decision record](../architecture/US01_ADMIN_SELECTION_DECISION.md).
Startup fingerprints are configuration identity, not CAS revisions or serving proof.
Tenant owner/admin roles are not platform permissions. Keep `ConversationModel`, the
existing profile registry, immutable receipts and Parser/SO authority unchanged.

`LLM_CONTROL_ENABLED=false` remains the default. Startup-only selection remains valid
when no environment control record exists. Controlled-mode bootstrap inserts **disabled**
only; neither startup active-profile configuration nor an unknown UUID activates anything.
The environment selection row becomes the sole authority once initialized. New binaries
in startup-only mode fence new model inference when that row exists. Delivered historical
replay bypasses current runtime selection; pending turns retain exact existing identity guards.

The separate platform grant is `LLM_PLATFORM_OPERATOR_IDS_JSON`: an explicit JSON list of
immutable principal UUIDs resolved through existing trusted authentication. Missing/empty
means deny all. No real operator IDs are inserted in source. GET and POST both require
this permission before control reads or calls. Snapshot fields match frontendPR200; status
is unknown unless live controller identity attests the exact approved pins. Failed loading
can return a disabled snapshot, never an advertised ready target. Internal safe outcome
and failure codes are retained in the activation audit, not provider payloads.

Migration `0025_llm_control` adds environment selection, append-only activation audit and
bounded inference leases. Its parent is the actual merged `0023_initial_conversation_turn`.
DraftPR193 separately reserves revision0024; there is no dependency on that unmerged KB
migration. If both merge, reconcile the Alembic graph under review before shared migration;
do not silently change the other Draft. PostgreSQL protects audit UPDATE/DELETE with a
trigger. The migration refuses downgrade while any environment/audit state is retained.

A row-locked CAS admits one transition and increments a monotonic fence. New inference
is fenced while switching. Network and model loading never occur inside DB transactions.
Existing leases drain first; after expiry the controller must still physically stop and
verify quiescence. Expiry is not proof of shutdown. Only verified readiness commits ready.
Lease checks before/after model phases reject late results; current pending-turn identity
validation remains unchanged. A disabled request performs no model inference.

Every controlled instance runs bounded reconciliation of already accepted transitions.
Claim leases allow crash recovery, and completion is conditional on the current claimant.
The separate controller persists intent/fences with atomic fsync/rename and process-wide
flock. Duplicate completed commands re-attest actual identity rather than restarting.
Known failed loading followed by verified stop commits failed/disabled; automatic recovery
never retries that failed load. An explicit fresh CAS can retry. Ambiguous failures remain
switching/fenced, with bounded backoff. No automatic fallback selects another profile.

The controller accepts environment/fence/transition/profile ID/registry hash only. Its
trusted server registry resolves pins. Lifecycle driver stop/start/inspect must be bounded
and enforce one physical serving slot, including verification that all old workers stopped.
The independent controller app verifies Google-signed exact-audience ID tokens and an
explicit allowed immutable workload subject. Inference credentials confer no lifecycle
permission. The Studio API receives no shell, SSH or Compute administration capability.

## Alternatives rejected

Process-local/environment-file selectors cannot fence multiple instances. Tenant roles
cannot confer platform authority. Expired DB leases cannot prove physical shutdown.
Changing reply validators, history, Matrix or boot defaults cannot repair model control.
No new model/provider registry, automatic quality approval or cloud infrastructure is added.

## Consequences and rollout gates

Code and disposable-controller tests do not establish a real API-to-VM connection.
Before activation, separately approve and implement the private TLS route from the existing
API caller VPC to the existing runtime, a trusted bounded host lifecycle driver, exact
controller audience/workload subject, and independent inference-only authorization. Do not
reuse Research Agent remote-execution privileges. The physical inference slot must reject
stale/mismatched profile identity, not reinterpret an old model name as the newly loaded one.
Pin/re-attest artifacts, runtime build, context/sampling settings and gateway configuration.
No public inference endpoint, new VM or paid warm capacity is authorized by this ADR.

Release sequence: reconcile migration graph; qualify disposable PostgreSQL upgrade/check;
authorize shared migration; deploy new binaries with control disabled; drain every older
API revision that lacks this fencing guard; verify private controller/driver and caller
permissions; provide reviewed existing operator UUIDs; enable controlled mode; observe
disabled bootstrap; activate an approved profile through CAS. Existing older binaries cannot
be retroactively fenced by new code, so draining them is a mandatory activation prerequisite.
No step is executed here. Missing migration/storage fences controlled inference and Admin
operations without disabling unrelated Studio routes. Storage failures never imply that
startup inference is safe. Registry changes require explicit operator reconciliation;
stale instance hashes cannot admit controlled inference or complete another release's switch.

## Validation

Focused local tests exercise HTTP authorization, RU/EN persisted model-double routing,
A→B→A/disabled, in-flight drain, stale/repeated CAS, restart/lost completion, failed load,
expired-lease non-quiescence, unconfigured storage/controller and private controller auth.
PostgreSQL migration, immutable audit, competing administrators and no-network-inside-lock
proof use the unchanged independently verified disposable CI container gate. Local SKIPs
are not PASS. Live switching, real model quality and live route readiness remain NOT VERIFIED.
