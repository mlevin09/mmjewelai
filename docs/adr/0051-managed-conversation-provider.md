# ADR 0051 — Managed text provider in the existing conversational control

Context: Owner approved external first-turn LLMs on 2026-12-01. PR #206 at
3fe7ea1 retains the single profile registry, PostgreSQL control and KB2 read path.

Decision: add OpenAI Chat Completions to that registry and reuse typed proposals,
SO/Matrix and reply validation. One exact supported snapshot serves both phases.
Vendor model IDs are checked on every response; no vendor weight hash is invented.
Activation checks model access and a synthetic completion. GET status checks access
and the retained successful activation; this is availability, not quality qualification.
The existing CAS/admission fence drains requests before switching managed routes.
Mixed registries still require the existing controller to stop/attest every local
worker; OpenAI never receives controller headers or lifecycle commands. A host
manifest covers exactly the local subset of the same registry. No migration.

The existing admin surface and additive operator-only `/v1/admin/runtime` expose
configured vs verified serving identity and published KB2 metadata/checksum. KB2
policy/profile checks and the configured checksum must match before OpenAI activation.
Checksum verification here means comparison with immutable published DB metadata,
not recomputation of the full professional catalog. Query diagnostics log claim,
revision, evidence and policy IDs only. No customer text or credentials are logged.
Historical 1.x receipts/hashes and replay remain unchanged; KB2 does not become a
new durable session binding or hidden reply context. That separate ADR0048/#204
contract remains a limitation, not implicitly implemented by this slice.

Alternatives: a second selector/registry would bypass SSOT; requiring vendor physical
shutdown is inapplicable; replacing SO guards with model authority is rejected.

Consequences: preprod defaults remain disabled. Review/apply migrations already in
#206, verify the real published KB2 pin/checksum and retained 1.x runtime, grant the
API service account access to only the existing OpenAI secret, configure existing
platform principal UUIDs, deploy/drain old instances, then explicitly activate via
CAS and run `tools/benchmarks/st01_live.py`. No deploy/activation occurs here.
The candidate `gpt-4.1-mini-2025-04-14` needs actual account access and RU/EN full-flow
qualification; API documentation alone is not a provider check. Its published API
retirement date is 2027-01-14; do not activate past availability. Supported snapshot
changes require review and the same probe, never implicit alias fallback.

## Owner-directed US-01 live defect correction, 2026-12-01

Context: successful OpenAI HTTP replies degraded at the factual guard, and an EN
compound material quote prevented body gold/color acceptance. Decision: after
independent parsing, narrow only a unique DIRECT Parser-backed material span in
an exact adjacent body color/material quote. SO/Matrix still determine acceptance.
OpenAI reply instructions separate saved facts from mentions and quantity questions.
An enumerated factual rejection permits one model rewrite with fixed non-sensitive
feedback, under the same lease and checked model identity; validate its text again.
No upstream retry, changed factual guard, template-as-model path or Qwen change.
Alternatives: trusting compound model quotes or relaxing guards loses source/fact
authority; unconditional fallback alone leaves the observed UX defect unresolved.
Consequences: a rejected draft can add at most one bounded completion. Final failure
remains explicit fallback. New sampling receipts disclose the rewrite bound; existing
receipts, context hashes and readers remain unchanged. No migration or activation.
