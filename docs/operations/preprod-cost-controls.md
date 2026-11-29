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
