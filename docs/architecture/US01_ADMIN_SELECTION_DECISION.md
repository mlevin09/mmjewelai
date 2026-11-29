# US-01 Admin runtime selection — bounded contract decision

EN MASTER · 2026-11-29 · Issue #191 · existing Draft PR #192 / frontend Draft #200.
Status update 2026-11-29: Owner approved code implementation of this decision package.
Implemented behavior and remaining activation prerequisites are recorded in
[ADR0049](../adr/0049-environment-conversation-control.md).
Shared infrastructure changes, migration application, deployment and activation remain gated.

The sections below preserve the original pre-approval evidence/decision request. Their
NOT IMPLEMENTED/BLOCKED statements describe that historical checkpoint, not current code.

## Verified baseline and completed safe subset

Target `cf702764c53b011c5ac4e828b9e5ecb51736dc61`; retained PR192 commit
`0eebb3398adb2d762724108c624738390d8a21ee`. Integrated target by ordinary merge,
without rewriting published history. PR200 head `6c3624cda3c2cceff618d72d9796c2ecf70ac56f`
expects the Owner-specified GET/POST snapshot; its UI is not changed here.

Reuse the existing registry parser, adapter factory and ConversationModel. Added
`describe_registry(raw, active)` shares the same validation/selection code and returns
only selected configuration, a deterministic configuration fingerprint, sanitized
profile descriptors and **unknown** runtime status. `serving_profile=None` means
unobserved, not disabled or stopped. Approval, selection, health and quality are not
conflated. Listing inactive bearer profiles does not require/retrieve their secrets.
Fingerprint changes with relevant pins or selection, but not registry list order.
It is **not** a durable activation revision/CAS token or an operational Admin API.
No endpoint, auth reference, secret, topology or privileged control is returned.

PR192 startup selection/disabled mode and A→B→A tests, historical/pending-turn guards,
STT telemetry and min0/max1 probe changes are retained. Inference remains one startup-
selected adapter per process. Cross-instance live switching/exclusivity is NOT implemented
or claimed. Existing `checked_reply`, Parser/SO/Matrix, receipts and hashes are unchanged.
Model quality is a separate gate and does not prevent this connector work.

## Exact missing authority, not a quality gate

`packages/auth/src/jewelai_auth/contracts.py` defines only `VerifiedIdentity`
(issuer/subject/email/display_name), `AuthenticatedPrincipal` (principal UUID/email/name)
and tenant `MembershipRole` owner/admin/member. `policy.py` manages only organization
memberships. Identity Platform verifier returns those identity fields, not platform
claims. Repository search found no platform-operator grant or Admin LLM route.
Tenant ownership cannot be reinterpreted as platform permission.

The supplied prompt approves the public request/response shape, but explicitly gates a
new durable contract/migration and unspecified platform security authority. There is
no shared environment selection/audit/lease storage or approved bootstrap operator.
Therefore GET/POST routes and process-local activation were not installed. No arbitrary
operator IDs, custom claims or tenant privileges were invented. D3 is NOT IMPLEMENTED,
not a green denial-only stub. Configuration fingerprint does not masquerade as its revision.

## One recommended Owner decision package

Approve the following narrow **control contract** together, before implementing mutation:

1. **Platform authorization:** server-managed allowlist of existing immutable principal
   UUIDs, with bootstrap IDs supplied through reviewed server configuration. Empty means
   deny all. No tenant-role, email, browser parameter or UI visibility grants access.
   Same platform permission for GET and POST; 401/403 before any mutation/control call.
   UUID allowlist avoids changing identity readers or rewriting historical identity data.
2. **Shared storage / code-only migration:** one environment-keyed PostgreSQL selection
   row plus append-only activation audit and bounded in-flight/transition lease records.
   Fields: selected/requested profile, pinned registry hash, opaque revision, transition
   ID, state (disabled/ready/switching/failed), operator identity, timestamps/outcome.
   Keep secrets and model responses out. Approve the additive durable schema and its
   code-only migration; shared migration/deployment still require separate release approval.
3. **Safe switching semantics:** DB-locked revision CAS admits one transition. New
   inference is fenced while switching; retain per-turn model identity and pending guards.
   Do not keep a DB transaction open over network/model loading. Drain bounded leases;
   fence/stop old runtime and verify stopped before loading new exact pins. Verify serving
   identity/readiness before final ready commit. Failures record disabled/failed, never a
   fictitious success. Repeated commands converge on the existing transition. Crash recovery
   must reconcile actual runtime before clearing the fence; expired lease alone is not
   proof that old inference stopped. Across all API instances only the committed ready
   selection may admit new inference. GET uses the Owner-approved snapshot schema; the
   optional selected/serving distinction needs explicit frontend agreement if exposed.
4. **Runtime executor and network authorization:** use existing VM/control infrastructure,
   with profile-ID-only lifecycle commands, no arbitrary shell in the Studio API. Review
   the private inference-only HTTPS gateway, certificate trust and route between existing
   API caller VPC and VM VPC; authorize only the API workload for inference. Controller
   authority stays separate from inference authority. No public model endpoint, broad
   compute/SSH administration, new VM, warm capacity or silent boot-default change.
   Concrete IAM/firewall/TLS plan must be reviewed before any shared changes. Models' quality
   qualification is recorded separately and is not a precondition for connector testing.

An in-memory selector, an environment-file write on one instance, tenant-admin access,
and reusing unrestricted research remote-exec credentials in the API are rejected alternatives.

## Read-only operational evidence and unverified boundaries

2026-11-29 Compute MCP: project mmjewellai-preprod, zone europe-west1-b,
instance jewelai-llm-lab, ID8540966569077646041, e2-standard-2, **TERMINATED**.
No VM was started or changed in this continuation. Fresh guest hashes/permissions,
serving model, real A→B→A and RU/EN inference are NOT VERIFIED here; November20 evidence
is historical, not a fresh qualification. Avoid paying for an operator-only check that
cannot establish the gated deployed API path.

Current API revision `jewelai-preprod-api-00033-pfq`, workload identity
`jewelai-api@mmjewellai-preprod.iam.gserviceaccount.com`, Direct VPC
`jewelai-preprod-stt-caller`, private-ranges-only. No new runtime route/TLS/identity
binding was activated. Guest localhost/default-VPC evidence from November20 must be
rechecked before the network plan; do not claim it freshly attested here.

## Acceptance map for this bounded continuation

D1 registry validation/read-only description and old configuration switching: targeted
tests; no real profiles installed/approved. D2 exclusive startup selection retained;
shared dynamic fencing NOT IMPLEMENTED. D3 Admin GET/POST NOT IMPLEMENTED, exact control
contract gate above. D4 real switching NOT VERIFIED. D5 no privilege/control/network
expansion; descriptor omits sensitive fields, unknown remains unknown. D6 historical and
pending guards retained; targeted regression results reported with final SHA. D7 exact-head
CI separate from local tests and independent acceptance; no Full Regression. D8 same Draft
PR, final diff/test receipts and this decision package. STT changes carried forward;
no new speech work or live latency claim. No merge, deployment or catalog activation.

## RU TRANSLATION

OWNER-GATED BLOCKER, 2026-11-29. База cf702764c53b011c5ac4e828b9e5ecb51736dc61;
PR192 сохранён и объединён с актуальной базой без переписывания published history.
Frontend PR200 не изменён. Реализован безопасный `describe_registry`: общий parser
реестра, выбранная startup configuration, стабильный hash, публичные descriptors,
status unknown и serving_profile=None. Нет secret lookup или сетевых calls. Это не
Admin snapshot, durable revision/CAS или доказательство работающей модели.

Существующий auth содержит identity и только tenant owner/admin/member. Platform grant,
bootstrap operator и shared selection/audit/lease store отсутствуют. Промпт отдельно
требует Owner gate для нового durable-контракта/миграции и недостающей security authority.
Поэтому Admin GET/POST и process-local activation не подключены; tenant-права не повышены.

Одно рекомендуемое решение: одобрить control contract из EN пунктов1–4 — server-side
allowlist неизменяемых principal UUID (пустой deny-all, никакой привязки к tenant role/email),
additive PostgreSQL environment selection + append-only audit + transition/in-flight
leases и code-only migration; DB CAS/fence, drain старых requests, stop A перед load B,
проверка pins/readiness до ready commit, безопасный disabled/failed исход и recovery без
предположения «lease истёк — inference остановлен». Runtime executor ограничен profile IDs;
private HTTPS/TLS/VPC/IAM plan требует review до shared changes. API не получает arbitrary
shell/Compute admin. Shared migration/deployment — отдельное разрешение. Нового сервера/
VM/платной capacity и смены boot default не предлагается без доказанной необходимости.
Качество модели отдельно от connector acceptance, оно не является этим blocker.

Свежий Compute read: VM ID8540966569077646041, e2-standard-2, TERMINATED; её не запускали.
Свежие guest hashes/permissions/model serving, настоящий A→B→A и RU/EN inference здесь
NOT VERIFIED; данные November20 остаются историческими. API revision00033-pfq, service
identity и caller VPC подтверждены read-only. Старые localhost/default-VPC наблюдения
требуют перепроверки перед network plan. D1 проверяется targeted tests; D2 shared switching
не реализован; D3 gated; D4 NOT VERIFIED; D5 права не расширены; D6 прежние guards сохранены;
D7 exact-head CI отдельно; D8 тот же Draft PR и evidence. STT/min0/max1 сохранены без новой
speech-задачи и claims улучшения. Merge/deploy/activation не выполняются. RU не вводит новых
требований сверх EN MASTER.
