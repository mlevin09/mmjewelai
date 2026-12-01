# Knowledge P1 remediation and integration handoff

EN MASTER, 2026-11-29. Owner assignment: PR193 + PR192 P1 remediation.
Original target cf702764c53b011c5ac4e828b9e5ecb51736dc61;
PR193 predecessor8480d6ca150a1ca1fdc583b0fda9767793005c5d;
PR192 predecessor e527e8d4d8fed23c57aa983c53ca0c4ea93b5a81.
No shared migration, release activation, deployment, paid inference or IAM/network change.

## Fixes and invariants

- KB01: a release header must be sealed in the same transaction (deferred PostgreSQL
  constraint trigger). Claims, artifacts and release-specific legacy membership reject
  INSERT after sealing; UPDATE/DELETE/TRUNCATE remain forbidden. Sealing verifies complete
  manifest membership counts/checksum linkage. Source provenance is append-only in the seal.
  Attribute definitions are append-only too. Global draft legacy discovery cannot change
  an old release's pinned K-ID results; publication snapshots exact mappings.
- KB02: portable format2.0.0 adds deterministic `legacy_map`, source revision audit and
  original release provenance plus `package_digest`. The existing contract2.0 composition
  checksum algorithm is unchanged. Validate actual supplied content before replay, compare
  the entire package for an existing ID, reject immutable revision/metadata collisions,
  and roll back failed imports to a savepoint. Source audit fields are preserved, while
  local import is separately logged. Parent release IDs remain in original provenance/
  manifest even when the independent target does not contain that parent history.
  Legacy v1 content checksums can still be verified, and identical replay against an
  existing complete release is safe. A NEW import lacking original provenance/K-IDs is
  refused: re-export v2 from its authoritative source; never fabricate missing mappings.
- KB03: opt-in routes also require explicit existing immutable principal UUIDs in
  `KNOWLEDGE_KB_HTTP_PRINCIPAL_IDS_JSON` (empty deny-all), independent of tenant roles.
  Trusted bearer verification resolves existing identity read-only, without creating or
  updating a login record. Fixed backend caller/purpose authority remains separate.
  A client-supplied X-Knowledge-Caller is rejected. No new administrator HTTP interface.
- KB04: revert enforces the recomputed validation errors before writing any release.
  Tests exercise invalid policy, missing pinned evidence and bad qualification under
  intentionally malformed historical fixture compositions, with unchanged history/pointer.
- KB05: one deterministic evidence-level evaluator is shared by seed requalification
  and publication/revert. Full assertion scope, subject, value kind, actual recorded
  fragment and source precision are checked. One matching source cannot hide another
  inconsistent/unbound source. Recorded harmless rounding is context, not extra precision
  proof; material source disagreement blocks VERIFIED. Explicit `context` links grant no
  proof. Missing chart points, a mere table locator or unrecorded prose equivalence remain
  insufficient. This is conservative verification, not a professional source replacement.
- KB06: release-aware native PostgreSQL full-text filtering, GIN indexes, deterministic
  rank + claim-ID tie-break and limit20 (maximum50) replace full-corpus Python scanning.
  Search performs a bounded join, not per-claim lookups; REJECTED is excluded, references
  carry caveats, and no result grants prompt. Factual access still resolves pinned lineage.

## Corpus and preservation

The two v1.6.2 seed files and their source identifiers/values are unchanged. All17,682
K-IDs remain mapped/explained;14,658 claims,4,230 terms and62 source records are retained.
Under the new source-proof gate the corpus yields120 VERIFIED /14,272 REFERENCE ONLY /
266 REJECTED;155 originally proposed VERIFIED records are demoted (the prior evaluator
reported256/14,136/266 and19 demotions). Pilot:68/217/2,53 demotions.

These are new disposable qualification results, not rewriting an existing release.
No shared release was republished under an old ID, no stored bytes/hash was rewritten,
and no production catalog was activated. Existing published revisions remain immutable;
legacy releases can remain readable even when a NEW import/republication would fail the
stricter current validation. Genuine content corrections require new revisions/releases.
GOST locators omit the grade/value row; shortened Stuller fragments omit many chart points;
unrecorded normative paraphrases are not exact assertion proof. Keep these records and
reasons as references rather than manufacture evidence or preserve a target VERIFIED count.

## Focused evidence and gates

Local service/HTTP tests use disposable SQLite for application logic only, never as proof
of PostgreSQL triggers or read-only enforcement. Four service scenarios cover independent
DB round-trip, tampering/replay/savepoint rollback, actual revert negatives, principal-only
HTTP and multi-source/precision/scope positives/negatives. Domain's existing13 contract
cases remain. Source positive control also covers an explicit synthetic GOST row versus
its insufficient table locator. Real corpus publication/search and direct SQL mutation
proof run only behind the unchanged independently verified disposable PostgreSQL gate.

The new late-INSERT and invalid-revert assertions extend the existing immutable-membership
and revert lifecycle cases, reusing their publication fixtures. No prior assertions or
mandatory cases were removed. No CI selector/case-cap exemption is introduced. Exact-head
workflow results and measured query receipts belong in the final PR/evidence report;
SKIP and pending are not PASS. Full Regression remains separately Owner-gated.

## Integration

Knowledge retains ADR0048. Runtime profiles move to0050, diagnostics to0051; Admin control
keeps0049. Corrected PR193 is the earlier dependency; PR192 incorporates it by ordinary
merge and uses migration0025 parent0024. No previously merged migration is altered.
Combined upgrade/check/current and controller CAS/fencing must be verified on PostgreSQL.
PR200 frontend remains unchanged; independent review, release qualification, shared
migration, private host driver/TLS route and actual model serving remain separate gates.

## Local PR193 negative-review corrections — 2026-11-29

Starting HEAD `0639d509881966c8f4fbd6bd56f1702a827cd517`, local branch
`coordinator/pr193-p1-negative-remediation-20261129`. The requested baseline
`cf702764c53b011c5ac4e828b9e5ecb51736dc61` is the verified merge base. Read-only GitHub
verification found PR193 still Draft at that starting HEAD and PR192 separately Draft at
`c1941e8a4f7bb0084e894b68306e258169a2f20d`. Live `jewelai-v2` has advanced to
`5a6eab430fbfe1b0d50d82c6347a0e966eddf86c` with the parallel infrastructure work; this
local correction does not merge/rebase that work or change PR192.

- **P1-A implemented, PostgreSQL execution NOT VERIFIED locally.** The seal rejects
  non-published claim revisions and checks the kind, stable object ID, revision ID and
  published state of all six artifact kinds. This closes the missing polymorphic-FK
  protection without changing tables, historical checksums or existing FK definitions.
  Evidence links must also be members of the same release; a globally valid evidence FK
  cannot substitute for release-local membership. Already-published revisions can still
  be shared by multiple releases. The existing unmerged 0024 migration is corrected in
  source only; no database migration was executed.
- **P1-B implemented, focused local PASS.** Format2 verification requires a complete
  revision audit object, nonblank string reason/author, an author that fits the existing
  column, and a parseable ISO datetime (not a date alone). Both claim and artifact entries
  are checked before any session access, including savepoint creation, flush and replay
  lookup. Import has no fallback that manufactures original audit under the local actor.
  Valid package provenance stays byte-identical under canonical serialization, and the
  actual imported revision audit retains the original fields. Composition checksums,
  source strings, original timestamp representations in provenance and v1 identical
  replay behavior are unchanged.
- **P2-C unresolved at that checkpoint; superseded by the follow-up below.** ADR0048 requires published-only reads,
  but published REJECTED records also exist. `KnowledgeApi.evaluate_claim` currently
  returns their claim/revision IDs, status, scope and `rejected claim` reason while hiding
  the value. Removing these rows with RLS changes that observable result; simply revoking
  base-table reads also breaks the current ORM path. The missing contract decision is
  whether `kb_reader` may receive this sanitized rejection metadata through a restricted
  SQL projection, or must see the same result as an absent claim. No new reader projection
  or changed rejection semantics is invented here. This is an open P2 security limitation,
  not a claim that the current grants satisfy ADR0048.

Focused evidence (local checkout sources explicitly precede installed editable packages):

```sh
task_pythonpath="$PWD/apps/api/src"
for source_dir in "$PWD"/packages/*/src; do
  task_pythonpath="$task_pythonpath:$source_dir"
done
export PYTHONPATH="$task_pythonpath"
python3 -m pytest -q -rs apps/api/tests/test_knowledge_kb_remediation.py \
  apps/api/tests/test_knowledge_kb_postgres.py::test_ac01_published_rows_and_membership_are_immutable_in_postgres \
  apps/api/tests/test_knowledge_kb_postgres.py::test_ac01_truncate_and_direct_published_insert_are_rejected
python3 -m pytest -q -rs \
  apps/api/tests/test_knowledge_kb_postgres.py::test_ac08_block_is_disabled_and_rules_are_metadata_only \
  apps/api/tests/test_knowledge_kb_postgres.py::test_revert_creates_a_new_release_and_leaves_history_unchanged
python3 -m alembic -c packages/persistence/alembic.ini upgrade \
  0023_initial_conversation_turn:0024_knowledge_kb_foundation --sql
```

The first command completed **4 PASS, 2 SKIP** (29.69s). The audit-only test was first
**RED** on the original code (`{}` with a valid digest was accepted), then **GREEN**
(14.91s); its regression covers 44 malformed claim/artifact audit cases and verifies
zero session interaction on rejection. The second command is also guarded and locally
**SKIP**, not PostgreSQL proof. Its all-artifact regression reuses the existing synthetic
rule release, tests draft/missing/wrong-object references, the composite claim FK,
cross-release evidence exclusion, legal published-revision reuse and UPDATE/DELETE
immutability of every artifact kind. The revert fixture now expects the seal to prevent
creation of an unpinned-evidence historical fixture on PostgreSQL; the other invalid
historical compositions still exercise revert validation.

Offline Alembic SQL generation **PASS**; changed-Python Ruff check/format and `git diff
--check` **PASS**. No independently verified disposable PostgreSQL is available in this
local session (`GITHUB_ACTIONS` and the CI target are unset). The safety gate is unchanged;
no local PostgreSQL, external database, cloud resource or provider was called. No full
regression, push, new exact-head CI, independent acceptance, merge or deployment is claimed.

Local commit attempt: `git add` of the five changed files followed by `git commit -m
'fix(kb): reject mutable seal references and incomplete source audit'` was **BLOCKED**
before staging. Git could not create
`/Users/user/.local/share/jewelai-dispatcher/repo/.git/worktrees/PR193-FIX/index.lock`
(`Operation not permitted`). Git metadata is outside this session's writable roots and
approval escalation is disabled. The edits remain uncommitted; HEAD is still
`0639d509881966c8f4fbd6bd56f1702a827cd517`. No attempt was made to bypass the sandbox.

## PR193 release-audit and reader follow-up — 2026-11-29

Starting exact HEAD: `04fb2edb45feecc294a41ca48d48a53d8ff804ed`. Read-only live verification:
PR193 is Draft at `0639d509881966c8f4fbd6bd56f1702a827cd517`; PR192 is Draft at
`c1941e8a4f7bb0084e894b68306e258169a2f20d`; `jewelai-v2` is
`5a6eab430fbfe1b0d50d82c6347a0e966eddf86c`. Merge base remains
`cf702764c53b011c5ac4e828b9e5ecb51736dc61`. The current working protocol, single backlog
and Boundary Contract were read from their authoritative linked documents.

The requested local commit uses branch `fix/pr193-complete-audit-published-reader` in the
independent clone `/private/tmp/jewelai-pr193-audit-reader-fix`. Its Git metadata is inside
the writable directory; the original dispatcher checkout and its shared metadata are untouched.
No remote is configured on the clone. This follows the explicit local-only assignment;
no PR write, push, merge, cloud/shared database operation or deployment is part of this task.

- **Mutable seals:** retain the preceding fix and focused negative cases for claims and all
  six artifact kinds, exact stable object/revision identity, release-local evidence and
  legal reuse of published revisions. PostgreSQL execution is still NOT VERIFIED locally.
- **Complete source audit:** format2 now requires the exact existing release audit fields,
  original publisher/time, publication kind, parent, changelog, checksum, manifest, validation
  report and diff report. Report shapes and publication counts are checked. Missing, empty,
  malformed or internally inconsistent audit fails with `payload_conflict` before any session
  interaction, even after recalculating the digest. Source revision checks remain intact.
  Valid source provenance round-trips unchanged; importer identity is separate. A reverted
  release can retain a source parent and a different diff baseline absent from the target DB.
  Original timestamp spellings, composition checksums and identical v1 replay are preserved.
- **Published-only reader:** the earlier claimed REJECTED-policy blocker was unnecessary.
  Publication state and qualification status are independent. RLS hides drafts and their
  metadata while retaining published REJECTED records and existing API behavior. All 22 KB
  tables have explicit reader/admin policies; draft mappings to already-published objects
  and draft change-log entries are hidden too. Existing admin publication/immutability remains.
  The existing unmerged migration 0024 is corrected, with policy teardown on downgrade;
  no new migration, tables, schema version, dependency or professional catalog is introduced.

Focused evidence uses this clone's package source paths ahead of installed editable packages:

```sh
task_pythonpath="$PWD/apps/api/src"
for source_dir in "$PWD"/packages/*/src; do
  task_pythonpath="$task_pythonpath:$source_dir"
done
export PYTHONPATH="$task_pythonpath"
python3 -m pytest -c apps/api/pyproject.toml -q -rs apps/api/tests/test_knowledge_kb_remediation.py
python3 -m pytest -c packages/domain/pyproject.toml -q packages/domain/tests/test_knowledge_kb_contract.py
python3 -m pytest -c apps/api/pyproject.toml -q -rs apps/api/tests/test_knowledge_kb_postgres.py -k \
  'ac08_block or ac01_published_rows or ac01_truncate or revert_creates or release_package_moves or downgrade_refuses'
python3 -m alembic -c packages/persistence/alembic.ini upgrade \
  0023_initial_conversation_turn:0024_knowledge_kb_foundation --sql
```

The added missing-publisher/time negative was observed RED on the starting implementation,
then GREEN after the validator change. SQLite service tests cover real import/re-export,
replay/tamper rollback, rejected audit before session access and revert import without parents.
Actual focused run: **16 PASS / 6 SKIP / 1 FAIL** (75.45s). The failure was a test-runner
namespace collision from collecting API and Domain roots together: the HTTP fixture imported
Domain's `conftest`. Re-running only that HTTP case with `-c apps/api/pyproject.toml` gave
**1 PASS** (14.50s). Total covered cases: **17 PASS / 6 SKIP**, with no remaining observed
test failure. Commands above keep the two test roots separate for reproduction.
The new guarded role assertions reuse the existing all-artifact release fixture: actual
`SET ROLE`, direct SQL draft visibility, all-table reader write denial, admin draft editing,
published API/export equivalence and admin publication. This does not expand CI selectors or caps.

Offline SQL generation, single Alembic head, all 22 policy pairs, retained seal guards, Ruff
and diff checks PASS. PostgreSQL upgrade/check, triggers, RLS execution and PR192 combined
migration compatibility remain NOT VERIFIED: the unchanged independent disposable gate skips
locally. No full regression or fresh exact-head GitHub CI is claimed. Separate independent
Codex review and coordinator acceptance are still required before integration.

The separate read-only Codex reviewer found an additional compatibility defect in local
commit `f10762003a8a5c19962b0838b468281afd1b25b2`: the initial entity policy omitted six
ancestor-only entities needed by portable export (18 exported versus 12 directly referenced).
The follow-up preserves the recursive published ancestor closure through a narrowly scoped,
schema-pinned SQL helper. Unrelated draft entities remain hidden. Guarded tests now explicitly
check the six ancestors and reject temporary-table shadowing; see ADR0048 for definer scope.
This finding supersedes the initial claim of complete reader/export compatibility. Final
PostgreSQL role execution still requires exact-head CI; the SQLite predicate probe is not RLS proof.
The repaired helper's recursive SELECT (only its PostgreSQL text cast adapted for SQLite)
returns all 18 required entities, including those six ancestors, and excludes a newly added
unrelated draft term's child/parent: PASS. The first probe attempt used an invalid synthetic
term fixture (`context` object instead of text); correcting that fixture produced this result.
Offline SQL regeneration, changed-Python lint/format and diff checks also PASS after repair.
