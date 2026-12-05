# Prompt Enrichment external-text source cutoff — 2026-12-05

Status: Owner-directed source cutoff; local candidate, independent verification pending.
This is a source migration note, not a new architecture or contract decision.
Date: 2026-12-05.

## Context and decision

The Owner withdrew external text inference from Prompt Enrichment. This supersedes
ADR 0051's managed text execution permission, without changing stored receipts,
Product State, Parser, KB2, Matrix, reply QA or existing public request/response DTOs.

Delete the OpenAI conversation implementation and its registry/settings/admin
composition, access checks and activation probes. Only the existing private Qwen
configuration can compose a Prompt Enrichment text adapter. Previously stored
external-provider identities remain evidence; they never authorize a new call.
Delivered reads/replay retain their existing verification. Pending work cannot be
silently resumed with a different provider.

The legacy `POST /sessions/{id}/text-intake` URL is retained but returns the existing
scoped retired-contract response after ownership/CAS checks, before Message append,
external interpretation or State changes. Native first-turn/continuation routes
remain the supported Prompt Enrichment path. A disabled/unavailable internal model
is a no-write failure, not permission to fall back externally.

## Independent visualization consumer

The Google text package has a separate existing consumer: explicit iterative edits
of an already selected generated image. It is retained for that consumer only.
Both initial and subsequent iterative-edit messages require an owned READY generated
source Asset before append or external interpretation; the private application
method checks that source again before its sole `understand` call. A reference
upload or a session without Current Visual cannot enter this path. Existing legacy
text-understanding environment names configure this image-edit capability only.

OpenAI/Google image gateways, their endpoints, the generation worker, GCS, queues,
OIDC and workload identities are unchanged. No dependency is removed merely because
it is shared with that post-visualization consumer. There is no migration, receipt
rewrite, deployment change or new environment.

## Alternatives and consequences

Disabling credentials/selection alone was rejected because it retained executable
external PE branches. Deleting the shared Google package was rejected because it
would break the independent post-visualization workflow. No replacement parser,
provider fallback or new model is introduced.

External-adapter-only tests are retired on this source tree. Their existing modules
now assert denied composition, immutable historical source, and image/text isolation.
The current KB2 wire/provider guards retain their Qwen assertions. Old schema-2
ST02 wire and Knowledge1/OpenAI professional-delivery exercises are retired instead
of being relabelled current KB2 acceptance; native KB2 wire/history/Story checks remain
explicit current coverage. No mocked parameter/quality test was executed here.

The original CI ownership components and historical vectors remain unchanged. The
exact cutoff transition adds five control/composition pins and transition-scoped
coverage, validated before substitution. Unlisted/hybrid pins fail closed. This
corrects source qualification for retired code; it does not change workflow identities,
mandatory release qualification, permissions, budgets or deployment authorization.
Historical source and its tests remain in Git for their historical trees.

## Verification boundary

Focused CI denial checks cover rejected external composition, pre-enrichment
no-write route admission, tenant/CAS guards, and unchanged retired control history.
They generate no model answers and are not parameter fidelity or Story acceptance.
Positive acceptance requires actual Qwen, the real Parser/published KB2/PostgreSQL,
QA and authenticated Studio on the exact deployed candidate. It remains NOT_RUN
until the internal runtime can complete the original input within its unchanged
operational limits. No mocked parameter result replaces that evidence.

## Existing-environment QA launch path (coordinator, NOT_RUN)

Use the existing authenticated Studio at `https://preprod.jewellai.online` and API
at `https://api.preprod.jewellai.online`, as pinned by the existing browser journey.
First verify the separately deployed exact SHA and normal operator metadata:

```sh
python3.12 tools/benchmarks/st01_live.py \
  --api-origin https://api.preprod.jewellai.online \
  --output /private/tmp/st01-qwen-real-preflight.json
```

Authentication prerequisite: an already authorized operator bearer supplied as
`JEWELAI_BENCHMARK_TOKEN` through the existing safe operator environment, never
recorded in a command argument or evidence. This invocation has no `--execute`:
it only reads normal API metadata. Do not run that older benchmark's four-case
execution as a substitute for the original mixed-stone journey.

Require actual serving private Qwen identity, PostgreSQL and the explicit published
KB2 checksum. A disabled model/503 proves containment only; stop positive QA there.
When ready, use one fresh owned synthetic Studio session and send the exact
`PROFESSIONAL_REQUEST` from `apps/web/e2e/us01-browser.cjs` once (raw SHA256
`3aa9f91a9e1cf886dd429780445068232a67cb1c5e1961e25e30e816a251d771`).
Record the real HTTP first-turn receipt, Parser/source qualification, Matrix outcomes,
committed typed18K/metal/product and three distinct neutral groups, and actual QA/model
reply. No invented count/location; an unqualified exact shade is unresolved, never
silently replaced or counted as accepted. Then exercise the current Studio's one
relevant clarification/Skip, source-bound correction, and fresh GET/reload. Confirm
all unrelated groups and protected facts survive. No API/model/KB/DB substitution
and no visualization/generation action belongs to this check. Real-provider/Studio
positive evidence remains outstanding until Qwen completes within its unchanged limit.
