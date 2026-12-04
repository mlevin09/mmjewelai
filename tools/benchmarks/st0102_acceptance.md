# One ST-01/ST-02 backend acceptance journey

This opt-in script is prepared against product `4bc27fc1c4b9337e7033e0db31558c5241790ef1`.
The expected tested SHA is supplied explicitly; the preparation base is not a deployment claim.
It has **not been executed against preprod**. The original `st01_live.py` is unchanged.
No UI, fixture, model double, KB seed, DB access, provider configuration or CI dispatch is used.
Allowed origins are exactly `https://api.preprod.jewellai.online` or explicit
`http://127.0.0.1:<port>` for the isolated exact-candidate runner. Other hosts, hostname
aliases, URL paths/credentials/query/fragments and redirects/proxies are rejected;
automatic retries are disabled. A failed request stops this one journey.

## Prerequisites and invocation

The executing coordinator must independently verify the deployed product revision and
have existing authorized API access. Provision a **fresh empty EN / RR-C25 session** in
an existing own synthetic project through the normal authorized application, recording
its organization/project/session UUIDs. This script neither creates identities/tenants
nor searches for credentials. The existing platform-operator bearer must also be a
member of that organization. Supply it through the established secret environment
`JEWELAI_BENCHMARK_TOKEN`; never pass it as a CLI argument, print it, copy browser
storage or commit an environment file. The runtime diagnostic GET requires platform
operator authorization; an ordinary member bearer alone is insufficient.

With Python 3.12 and the repository's existing `httpx` dependency available, run from
this checkout, substituting the actual identifiers and independently approved runtime
pins (do not infer pins from the harness or substitute another release):

```sh
python3.12 tools/benchmarks/st0102_acceptance.py --execute \
  --own-synthetic-session \
  --expected-sha "$EXPECTED_CANDIDATE_SHA" \
  --deployment-receipt "$EXTERNALLY_VERIFIED_DEPLOYMENT_RECEIPT" \
  --organization-id "$SYNTHETIC_ORG_ID" \
  --project-id "$SYNTHETIC_PROJECT_ID" \
  --session-id "$FRESH_SYNTHETIC_SESSION_ID" \
  --provider "$APPROVED_PROVIDER" --model "$APPROVED_MODEL" \
  --profile "$APPROVED_PROFILE" --release-id "$PUBLISHED_KB2_RELEASE_ID" \
  --checksum "$PUBLISHED_KB2_MANIFEST_CHECKSUM"
```

`--expected-sha` is the complete 40-character candidate commit, not the old baseline.
`--deployment-receipt` names the existing sanitized external deployment/runner receipt
that the coordinator has independently verified binds that commit to this exact API
endpoint. The harness records its SHA-256 alongside the expected SHA. It does not
validate that external receipt's authenticity or claim a hash is deployment attestation;
output explicitly marks external verification as required. Keep the original receipt
with the result. A matching model/KB identity alone cannot prove the server's code SHA.
For an isolated candidate, add `--api-origin http://127.0.0.1:8000`; normal server auth,
organization scope, actual PostgreSQL/KB2 and model checks remain mandatory. No local
identity/model/KB substitution is authorized by this endpoint option.

Execution performs real writes/provider calls and needs the coordinator's execution
authorization. Do not execute merely to validate this script. There is exactly one
first-turn POST using the original `PROFESSIONAL_REQUEST` extracted from
`apps/web/e2e/us01-browser.cjs`, protected by its exact SHA-256. A receipt must not
already exist. Requests are never automatically replayed or retried. Retain the
explicit session ID for read-only diagnosis after a failed/lost response; do not
submit a new first turn to conceal the failure. Synthetic history is retained.

The single journey checks actual serving provider/model/profile and published KB2
release/checksum/policy/profile identities, a delivered model interpretation/reply,
committed earrings / gold / white / typed 18K, three distinct neutral stone groups
(oval sapphire, round brilliant diamond, pear diamond), and no inferred stone count,
center/side placement, weight or dimensions. **Exact sapphire color
`deep cornflower-blue` is required in committed State.** An absent, generic blue,
substituted or unresolved shade fails `exact_sapphire_shade_not_saved`; there is no
unresolved-shade waiver. No reviewed source authorizing such a waiver was established
for this harness. This deliberately may expose a published coverage/contract gap.

The original prompt does not warrant a closure question. After no-write admission,
a new explicit user concern (`I haven't decided which closure to use.`) starts the
same interaction. The script requires one model-phrased applicable closure question,
and uses the returned approved screw-back option. It snapshots State before the
uncertain message, then compares fetched State, the canonical revision and saved
details directly against that original snapshot before selection Send. A premature
write cannot pass by returning the same changed revision in the uncertain response
and reload. It sends the selection once, then checks the persisted closure and
unchanged other design fields. It then changes
only metal color to yellow using the current version-4 **inline** correction command
(one atomic POST, no generic Message POST). A separate authenticated HTTP client GETs
State4 and checks exact equality, group retention, old receipt immutability and stable
runtime identities. No completion, finalization or generation operation is requested.

## Read-only diagnosis of an explicit own synthetic session

Using normal existing authentication and the session's organization scope:

```sh
python3.12 tools/benchmarks/st0102_acceptance.py --diagnose \
  --own-synthetic-session \
  --expected-sha "$EXPECTED_CANDIDATE_SHA" \
  --deployment-receipt "$EXTERNALLY_VERIFIED_DEPLOYMENT_RECEIPT" \
  --organization-id "$SYNTHETIC_ORG_ID" --session-id "$SYNTHETIC_SESSION_ID"
```

This mode makes exactly one GET to the existing first-turn reader with
`turn_version=2.0.0`; it never submits, retries delivery or calls a model. Output contains
safe origin/failure codes and candidate reason/outcome counts, alongside the expected
SHA and external receipt hash. It does not print
text, source spans, receipts, bearer values, provider credentials or session/tenant IDs.
A diagnostic result cannot establish live acceptance or the original RCA by itself.

## Evidence states

- No mode: `NOT_RUN`, no credential read or network attempt.
- Missing explicit scope/auth/pins: `BLOCKED_NOT_RUN`, nonzero exit, no HTTP request.
- Live assertion/HTTP failure: `FAIL_CLOSED`, nonzero exit; fallback/zero saved stops
  immediately before clarification/correction. Only anonymized diagnostic codes/counts
  and safe identity/hash/check metadata are reported, never a receipt body.
- Read-only result: `READ_ONLY_DIAGNOSTIC`, not an acceptance PASS.
- Completed real API assertions: `PASS_API_ONLY`. Reply origin and factual verification
  are established by the server's verified reader; this is not independent linguistic
  review, authenticated Studio/browser acceptance, CI, deployment or publication approval.

Current preparation evidence is syntax/AST/format checking only, **live NOT_RUN**.
The earlier real preprod zero-saved failure remains unresolved until its exact retained
codes/outcomes are obtained; no hypothetical decoder case is its established cause.
