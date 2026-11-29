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
