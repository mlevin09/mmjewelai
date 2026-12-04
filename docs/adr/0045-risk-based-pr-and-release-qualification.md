# ADR 0045 — Declaration-owned PR checks and separate release evidence (EN MASTER)

Status: implementation proposed in PR #179; independent review pending.
Date: 2026-11-16. Assignment: CI-RISK-002.

## Context

The actual ROLES-001 diff (PR #178, fe5ec8466d2d6ca63a1fcb69483043aa0bbc3869)
selected 4,011 native cases. Its API group timed out at 1,200 seconds, despite
passing the directly relevant role/migration/HTTP cases. File-prefix bucket unions,
whole-package Domain/Parser/Prompts expansion and transitive test-file imports
were not accurate measures of the changed behavior. A separate post-execution
Full requirement prevented a complete targeted PR run from succeeding.

## Decision

Keep the existing pytest runner, case accounting, 800-case guardrail, PostgreSQL
identity gate, required Runtime API job and manual Full workflow. Routing v2 uses
changed Python declarations and explicit component ownership. Changed test functions
include all native parameters. Unknown shared declarations, resources and helpers
block with paths and names; they do not fall back to broad-prefix guesses.

Current shared bootstrap and test-support transitions have reviewed semantic
before/after source-hash pairs plus contract/integration ownership. These are CI
coverage registrations, not product compatibility paths or arbitrary future fixture
exemptions. A later edit invalidates the pair and blocks. Imports alone never prove
complete resource ownership. New source families require evidenced registration.
The v1 synthetic fixture-policy tests remain supported; the repository's active
configuration is v2. No v2 failure falls back to v1 routing.

A complete successful targeted PR run returns PASS while explicitly recording
NOT_QUALIFIED release status. Only validated Full receipt plus read-only GitHub
metadata on the exact release SHA can qualify a release. No automatic Full dispatch,
coverage skip, status override or branch-protection mutation is introduced.

## Owner gate: release enforcement

The existing preprod deployment workflow does not consume a Full receipt. Moving
that enforcement into the protected deployment path is a material rule change.
`tools/ci/release-gate.proposed.patch` is a tested, unapplied minimal proposal:
locate a successful exact-SHA Full run, download its attempt-bound receipt and
validate all coverage/authorization metadata before GCP authentication or image
build. Missing, failed, expired or mismatched evidence must block the release.
The read-only `qualification.py latest` discovery is implemented and tested.

**Owner must approve the deployment-rule insertion before integration/activation
of the separation.** The patch is not applied; neither preprod nor production
workflow is changed here. Existing deployment-request SHA/exact-plan safeguards
remain intact. A PR PASS is not evidence that this release condition is enforced.

## Alternatives and consequences

Rejected: raising timeouts/caps, dropping failing tests, import-reader inference,
PR-number exceptions and automatically executing Full Regression. Source-pair
coverage requires explicit review for a future shared fixture change; this
conservative maintenance cost is preferable to silently missing consumers.

A dedicated reference qualification workflow reuses the same runner on the exact
ROLES source with only candidate CI tooling/workflow overlays. It reports both
subject SHA and selector SHA and cannot qualify a release or override PR #178's
required status. Its descriptor changes trigger the bounded measurement; ordinary
CI-only Runtime checks do not execute API bodies. No product files or shared data
are modified, and all PostgreSQL execution remains serial and independently gated.

## Scoped ownership repair — 30 November 2026

Context: integrated ST-01 at `b91160753d` selects 995 cases against the unchanged
800-case guardrail. All 697 API cases protect changed behavior; suppressing or
sampling them is not justified. Unchanged canonical primitive units and unrelated
v1 selection/timing/partition tools are pulled in by unconditional component unions.

Decision: retain the persisted HTTP state invariants for changed callers; select
complete Domain tests when canonical algorithms change through their existing
owners. Route `pr_impact.py` and v2 configuration changes confined to `ownership`
to complete declaration-ownership/runtime-routing tests plus existing execution
failure and budget-boundary cases. Compare complete committed JSON before/after;
any shared or unknown configuration change retains full CI tooling. Other tooling,
runner, timing, qualification and workflows retain their full owner. Changed CI
test functions retain every parameter; unreviewed helper/import changes and
deletions block. CI-only ownership changes never select backend/database tests.

Alternatives rejected: raising the cap, splitting execution to evade it, dropping
API cases, and accepting skips. Consequences: routing is executable and covered by
positive and adversarial tests; future broader changes may still exceed the cap.
PostgreSQL gate, exact collection/execution accounting, required checks, independent
review and separate release qualification remain unchanged. Local routing success
does not certify hosted CI, PostgreSQL or ST-01 product delivery.


## Exact KB2 shipping-surface selection — 4 December 2026

Context: the ST01/ST02 KB2-only source and output boundary removes runtime1.x
loaders. Historical component unions consequently collect obsolete L/F fixture
modules, while the live source/State, correction and completion invariants remain
required. An import graph is triage, not evidence that every reachable test fails.

Decision: keep historical mappings/components unchanged. An additive active-surface
inventory names each historical target, its invariant/retirement disposition and
current executable checks. Before using it, verify the complete reviewed
baseline/current runtime and shipping pin pairs and the exact changed-path scope.
Missing, altered, ambiguous or additional source/resource authority blocks all
substitution. Unknown helper/test changes still pass through ordinary pair and
declaration checks; direct changed tests are never filtered. The selection artifact
retains the verification proof and every substitution, rather than reporting
historical-only tests as passed. A fixture's reviewed additional source pair can
name its own additional components; its original pair keeps its original owners.

Current checks include real persisted KB2 source/Matrix and typed/group ownership,
EN/RU clarification/reuse/conflict, KEEP/LOCK/CAS and raw-row rollback with a new
interpreter, original RU J7 correction/output, provider identity/pending recovery,
cutoff, published permission/pin and explicit retired-source rejection. Applicable
pure guards and the disposable PG engine/checkpoint/migration retention fixture
are extracted with unchanged assertion bodies; 1.x imports are not restored.

Alternatives rejected: removing global safety, allowing broad path wildcards,
keeping broken legacy imports on current trees, relabeling old receipts, or treating
retirement as a successful historical test. Historical trees retain their existing
regression owners. On a later base with the identical verified KB2 source/shipping
basis, unrelated paths continue through ordinary ownership rather than the old
transition SHA check. Unknown paths still block through that ownership; a changed
KB2 core pin blocks all substitutions until its coverage is reviewed. Backend
test-only changes use current safety on the same verified basis; CI-only stays CI-only.
The existing 800-case guard, native collection/execution equality, Runtime API/Web
identities, disposable PG gate and separate release qualification remain unchanged.
No Full dispatch, permission/workflow change or product behavior change is included.


### Story-focused inherited targets

The native800-case limit is a safety ceiling, not a review scope. The initial
679-case collection was not accepted as release-ready. For the pinned cutover,
use named canonical group/lock, Parser lexical/ownership, role authority/locale,
and selector failure/historical/future-base controls in place of whole unchanged
Domain/Parser/CI matrices. Keep current role HTTP/PG cases and every direct changed
test obligation; do not disguise omissions as retirement or direct-test exemptions.
If direct additions themselves exceed the authorized Story evidence, test-only
packaging/duplication must be resolved in their owning paths before calling the
selection ready. A passing budget alone is never that approval.

### Unpublished duplicate test packaging — 4 December 2026

The CI-only size boundary is superseded by explicit permission to review the new,
unpublished test additions. Historical test files, runtime and role imports stay
unchanged. Remove the copied provider endpoint/profile/configuration matrices:
their configuration classes and profile implementation are unchanged at the
reviewed cutover, now checked by an exact source-unit regression. Their original
historical checks remain in place. Retain one KB2 output-validation boundary for
each provider (identity, truncation, tool output, invalid DTO, permission error,
no retry/write or private logging), plus actual EN/RU pending-reply recovery.

Replace the copied reply-phrase/outcome Cartesian matrix with one bounded guard
per locale and affected behavior: positive value-bound commit acknowledgement,
and no question after closed outcomes. Every critical negated/uncertain/
conditional/question-shaped acknowledgement remains rejected. Keep generic
priority/protection, actual old-session and boundary/new-session cutoff checks,
and explicit UTC configuration validation. These remain naturally collected
executable tests; no direct-test exclusion or dormant helper is introduced.

The extra unpublished single-metal correction journey duplicates the stronger
EN/RU multistone correction/reload and retained-question applicability journey.
Only that duplicate is removed. Keep original mixed-stone/typed18K evidence,
neutral groups, exact send retry, all-row rollback, source/tenant/protection,
current completion/output and guarded PostgreSQL checks. Scope is justified by
changed branches, not by the800 ceiling. Report primary Story journeys separately
from named safety and required-check controls; do not call the native case count
a count of all adversarial inputs asserted inside a guard.
