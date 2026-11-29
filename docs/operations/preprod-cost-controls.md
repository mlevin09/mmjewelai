# Preprod cost controls and rollback

Scope: `mmjewellai-preprod`, `europe-west1`. Decision: [ADR 0050](../adr/0050-preprod-cost-baseline.md).
The Owner authorized bounded in-place optimization on 2026-11-29. This document does not authorize
future production changes, migrations, downtime scheduling or broader Terraform applies.

## Accepted configuration

| Resource | Accepted value | Retained behavior |
|---|---|---|
| Cloud SQL | ZONAL `db-custom-1-3840` | PostgreSQL 16 Enterprise, ALWAYS, 20 GB SSD, autoresize to 100 GB |
| Durability | daily backups, 14 retained, PITR 7 days | both deletion protections, encryption and access controls |
| Outbox schedule | `*/5 * * * *` | immediate API publication; durable retry fallback within 5 minutes plus startup |
| Stale recovery | `2,17,32,47 * * * *` | unchanged 1,800-second eligibility; sweep within 15 minutes plus startup |
| Asset reconciliation | `7,37 * * * *` | sweep within 30 minutes plus startup |
| Orphan cleanup | `17 3 * * *` | unchanged daily cleanup and retention rules |
| Cloud Run services/jobs | unchanged CPU, memory, images, identity and networking | scale-to-zero services; existing private boundaries |

Schedules retain the existing UTC time zone. No application deployment or schema migration is part
of this change. The stopped LLM lab, retained disks/models, running research-control VM and NAT are
preserved. Long-running load qualification for future Knowledge imports is still required before
increasing workload; idle measurements do not certify future capacity.

## Plan and verification discipline

Canonical root: `infra/terraform/preprod`; backend prefix: `preprod/platform` in the existing private
state bucket. Keep the state lineage and resource addresses. Do not commit state, binary plans,
JSON plans or credentials. Read-only plans must use existing immutable image digests and current
deployment inputs; invented image tags create unrelated rollout changes.

Run `terraform fmt -check -recursive infra/terraform`, preprod `terraform validate`,
`python3 infra/terraform/check_invariants.py` and
`python3 -m unittest discover -s infra/terraform -p test_preprod_cost_invariants.py`.
The Infrastructure workflow runs these guards, including negative controls.

For this bounded reconciliation, inspect these four targets:

```text
google_sql_database_instance.production
google_cloud_scheduler_job.maintenance["outbox"]
google_cloud_scheduler_job.maintenance["stale"]
google_cloud_scheduler_job.maintenance["reconcile"]
```

The post-change refresh-enabled targeted plan must contain zero resource changes. A targeted plan
does not establish a clean full stack. The 2026-11-29 full plan also proposed unrelated Identity
Platform phone-provider/default normalization and Monitoring dashboard serialization changes;
that plan was not applied. Inspect any remaining full-plan drift separately before a later deployment.
State was not manually edited or replaced; refresh during plan does not persist state changes.

Before future resize or rollback, confirm a recent successful backup, no running SQL operation or
deployment, known database identity, and a coordinated interruption window. Compare before/after
schema fingerprint, migration version and table counts; perform a committed write/read and rollback
in a session-local temporary table. Verify HTTPS, API authentication, authenticated Studio navigation,
queue/worker health and maintenance completion. Do not treat homepage HTTP 200 as full acceptance.

## Budget and cost visibility

An account-level monthly budget named `JewelAI preprod gross infrastructure — ILS 150/250/350`
filters only project number `483253159059`, in the billing account's ILS currency. Its amount is
ILS 250; actual thresholds are 0.6, 1.0 and 1.4, forecast thresholds 1.0 and 1.4. All credits are
excluded to track gross consumption. Default billing IAM email recipients are enabled. No Pub/Sub
automation or automatic shutdown is configured. Notification delivery itself needs an actual
threshold event; creating the budget is not proof an email was delivered.

The budget is an operator-managed billing resource, outside the application deployment state and
IAM. Its exact resource name, verified response and request payload are in the private evidence.
Budget API enablement is a prerequisite, not a paid workload. Do not grant billing-admin authority
to the application deployer solely to manage this control.

In Google Cloud Console, select the linked billing account → Reports → filter Projects to
`mmjewellai-preprod`. Use a daily chart and current month; group by Service, then SKU, to investigate
changes. Compare gross cost, ordinary free-tier savings and promotional credits separately. Check
Budgets & alerts for actual/forecast thresholds. A forecast is not a spending cap. Allow for billing
latency; changes on November 29 do not reverse already consumed October/November usage.

Cloud Run jobs have a minimum one-minute charge per execution. Their billable-instance-time metric
alone can understate this minimum. The accepted schedules produce 433 routine executions/day versus
2,017 previously. Price forecasts must use executions × max(runtime, 60 seconds), CPU/memory SKU
rates, retries and any additional ad-hoc jobs. Account-wide free tiers must not be assumed exclusive
to this project. Use current ILS catalog rates rather than a guessed currency conversion.

## Bounded rollback

Rollback is a reviewed operational action with another SQL restart; no rollback was performed.
After the same preflight checks, restore only capacity if required:

```bash
gcloud sql instances patch jewelai-preprod-postgres \
  --project=mmjewellai-preprod --tier=db-custom-2-7680 --quiet --async
```

Keep ZONAL and all durability/security fields. Poll the returned operation to DONE without errors,
then repeat database and application checks. Restore the prior schedules only if faster fallback is
required:

```bash
gcloud scheduler jobs update http jewelai-preprod-outbox \
  --project=mmjewellai-preprod --location=europe-west1 --schedule='* * * * *'
gcloud scheduler jobs update http jewelai-preprod-stale \
  --project=mmjewellai-preprod --location=europe-west1 --schedule='*/5 * * * *'
gcloud scheduler jobs update http jewelai-preprod-reconcile \
  --project=mmjewellai-preprod --location=europe-west1 --schedule='*/5 * * * *'
```

Update defaults, examples and guardrails to the accepted rollback through a reviewed change before
the next deployment. While this optimization PR remains unmerged, the old target-branch defaults
can restore the expensive configuration: do not deploy that older configuration blindly. Independent
review and merge remain separate from the already completed live updates.

## Final financial review and acceptance boundary (2026-11-29)

The Owner narrowed this workstream to infrastructure and finance. Record Studio continuation/intake
HTTP 409 and evaluation HTTP 422 separately as application defects. Complete Studio/generation-worker
workflow acceptance remains unverified; successful maintenance jobs are not worker end-to-end evidence.
Do not change application contracts, deploy a repair, migrate schemas, or resize SQL to reproduce them.
Infrastructure acceptance covers SQL availability/integrity, isolated committed TEMP-table write/read,
HTTPS/API health, scheduler/maintenance completion, unchanged network boundaries, effective Terraform
inputs and the project-scoped budget. Independent acceptance and merge remain separate.

October's confirmed ILS 945.14 baseline uses **billing period**, not charge period. The October invoice
SKU export reproduces SQL 637.26, Run 226.84 and Networking 79.17. Charge-period October instead shows
SQL 638.15 and Networking 79.15. Preserve both exports; row rounding can differ by cents from totals.
November 1–29 is incomplete and billing lags: the frozen SKU snapshot is 900.74 gross / 883.90 net.
A later all-five-projects view shows only preprod with nonzero November charges; it supports the present
free-tier allocation but cannot reserve December's account-wide allowances.

The revised December estimate uses 744 hourly units and one **calendar month** for monthly SKUs.
Catalog base-unit conversion factors are period-specific (October 744 hours, November 721); do not
reuse November's factor to inflate a full December month. Hold the verified November ILS rates
constant as an explicit forecast assumption; December's exchange rate is not yet known.

| December scenario | Expected ILS with current ordinary free-tier allocation | ILS if shared allowances are exhausted elsewhere |
|---|---:|---:|
| Minimal observed activity, no builds/storage growth | 333.04 | 356.00 |
| Normal development, observed service activity, 350 build usage-minutes, 25% average artifact growth allowance | 336.67 | 359.64 |
| Increased activity: services 10×, charged job time 2×, 1,750 build usage-minutes, artifact storage 2× | 481.58 | 506.45 |

These are estimates before tax, external AI/provider charges and new inference campaigns. No promotional
credits are assumed. Network Intelligence's currently published 100% discount is retained in both
columns; its gross SKU charges may still appear in a budget that excludes all credits. The realistic
normal service breakdown is SQL 167.91, Run 39.45, Networking 95.67 and Other 33.64. The previous 373.44
normal estimate is superseded: calendar correction -1.50, ordinary free allocation -22.97 and measured
workload/classification correction -12.30. Those are estimate corrections, not newly implemented savings.
The actual SQL/cadence changes still save a modeled 331.95/month at the same workload.

Networking grew because Research Control and NAT were introduced on November 12. The LB and two-rule
Armor policy existed in September. December retained fixed charges are LB 58.12, Armor 21.87 and
NAT/IP 14.88, plus measured traffic. Other grew with E2 research compute, retained images, Cloud Build,
two private STT DNS zones and nine research secret versions. The private report reconciles 96 SKU IDs
across October/November/December, records the FX change, and separates usage, free tiers and assumptions.

### Remaining alternatives: evaluated, not activated

- The LLM VM remains stopped; keep its disk/models. The control VM serves the existing OAuth/MCP
  entrance and durable lease store. Read-only inspection found its lease RELEASED and no inference
  process, but stopping it makes that entrance unavailable until a manual restart. It need not run
  between agreed research windows; continuous remote availability is a separate Owner choice.
  Its recurring compute is 21.42/month, or 0.0287923/hour. No downtime schedule or stop was introduced.
- NAT/IP costs 14.88/month plus traffic. Stopping a VM alone does not establish elimination of all NAT/IP
  charges. Private Google Access is enabled. A read-only probe reached the IAP private VIP with valid TLS,
  but this does not qualify authenticated IAP, OAuth certificates, OS updates and every runtime dependency
  without NAT. A private DNS alternative adds about 0.625/month and needs a complete connectivity test
  plus a maintenance-egress design before NAT removal. No DNS, firewall, IAM or NAT changes were made.
- Removing one of the two LB forwarding rules saves zero within the first-five-rule bundle. Direct
  Cloud Run domain mapping would lose the current Armor boundary and offers weaker TLS controls;
  replacing it or moving regions is not an authorized equivalent. Keep domain, HTTPS and rate limiting.
- Artifact Registry holds 213 images (120 tagged, 93 untagged), 16.55 GiB. Protect all 110 distinct
  revision/job image references and rollback needs. There are no untagged images older than 30 days;
  33 unreferenced untagged images older than 14 days have only 0.23 GiB of summed image size, with shared
  layers preventing an exact reclaimable-byte claim. At 0.31247 ILS/GiB-month this is at most 0.072/month,
  before any additional keep rules. A proposed dry-run policy is included in private evidence; nothing
  was deleted and no automatic cleanup activated. Deleting old revisions does not itself save Run CPU.
- Jobs already use the platform minimum 1 CPU/512 MiB and 60-second minimum billing. Further reductions
  require accepted recovery latency or application/execution changes. Preserve the accepted cadence.

Even removing all control compute and NAT fixed charges would leave about 296.74/month at observed
minimal activity, before residual traffic/maintenance and any replacement DNS cost. This is an
unimplemented lower-bound calculation with reduced research availability, not a qualified deployment
or a promise to reach 150–250. No additional safe live reduction preserving all current availability
was established in this final review. No persistent disk, model, secret version or image was removed.
