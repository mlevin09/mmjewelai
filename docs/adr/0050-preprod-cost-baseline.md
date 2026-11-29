# ADR 0050: Measured preprod infrastructure cost baseline

- Status: Owner-authorized infrastructure optimization; implementation pending independent review.
- Date: 2026-11-29.
- Scope: `mmjewellai-preprod`, `europe-west1`; production is unchanged.

## Context

The Owner authorized reversible in-place cost reduction, preserving data, PostgreSQL compatibility,
backup/PITR, deletion protection, authentication, private services and application contracts. The
October gross baseline was ILS 945.14; promotional credits are not savings. An earlier operation
already changed SQL from REGIONAL to ZONAL. Terraform must not reverse it.

Thirty-day hourly maxima show SQL CPU peaking at 15.54% of two CPUs; application database connections
peak at six. The database is 13.45 MB with 29 tables and 625 rows at the pre-change snapshot. Server
memory peaks at 3.81 GB, whereas database-process memory peaks at 0.592 GB. These are distinct metrics,
not interchangeable working-set measurements. PostgreSQL currently reserves 2.60 GB shared_buffers;
Cloud SQL's default scales with instance memory. Seven-day peak CPU is 12.67% and app connections three.

All five Cloud Run services already scale to zero with request-based CPU billing. Maintenance jobs
are separately instance-billed with a one-minute minimum per execution. The minute-by-minute outbox
alone completed 10,067 executions in seven days. Outbox, recovery and reconciliation are bounded
fallback/repair commands, not the synchronous publication path. ADRs 0016–0018 remain authoritative.

## Decision

Use ZONAL `db-custom-1-3840`, the minimum supported dedicated-core Enterprise configuration, with
unchanged 20 GB SSD, 100 max connections, daily backups retained 14, seven-day PITR, encryption,
network controls and both deletion protections. Shared buffers remain provider-managed. Verify memory,
connections, schema identity and temporary-table committed write/read/rollback after the resize.
Rollback is an in-place tier patch back to `db-custom-2-7680`, retaining ZONAL and all other settings.

For preprod only, run outbox every five minutes, stale recovery every 15 minutes at minutes
2/17/32/47, and asset reconciliation every 30 minutes at minutes 7/37. Staggering limits coincident
DB activity. Daily cleanup and all job resource limits, images, commands, service accounts, retry
settings and IAM remain unchanged. Immediate API post-commit publication is unchanged. Fallback
publication can take up to five minutes plus job startup; stale classification can take up to
15 minutes after the unchanged 1,800-second eligibility threshold; missing asset metadata can wait
up to 30 minutes after eligibility. These are operational cadence changes, not application rules.

Keep all service CPU/memory allocations until representative workload evidence justifies reducing
them. Retain the HTTPS load balancer, redirect, Cloud Armor and private STT/research network. Preserve
the running research-control VM and its NAT because they provide the existing private research
entrance; the LLM lab stays stopped and its retained disk/models remain intact.

Configure an alerts-only monthly ILS 250 budget filtered to this project's number, actual thresholds
ILS 150/250/350 and forecast thresholds ILS 250/350, excluding credits. Default billing IAM email
recipients remain enabled; no Pub/Sub action or automatic shutdown. Budget administration is an
account-level operational control, not delegated to the application deployer. Record its resource
identity and payload in private execution evidence and the operations report.

## Alternatives

- Smaller dedicated memory is unsupported: minimum 3.75 GiB. N4 requires more memory.
- `db-g1-small` (1.7 GiB/shared CPU) is cheaper but does not have demonstrated memory/connection and
  near-term Knowledge import/indexing headroom; it also lacks the dedicated-tier SLA. No trial on
  the shared database is justified merely to meet a price target.
- Keeping all three frequent schedules preserves faster fallback but pays minimum job billing for
  predominantly idle maintenance. Removing the jobs would compromise durable recovery.
- Replacing jobs with new private HTTP endpoints would require application/deployment changes and
  is outside this task. Scheduling SQL downtime would require a separate Owner decision.
- Removing HTTPS/private networking or deleting disks is not an acceptable cost reduction.

## Consequences and validation

The source defaults and example match the accepted cost configuration; CI guardrails detect an
accidental return to HA/two cores or the old schedules. A rollback must update source before the next
ordinary deployment. This is a preprod exception to ADR 0023's original capacity/availability parity;
its security and durability boundaries remain in force. No Knowledge/US-01 migration is applied.

Inspect the canonical Terraform plan before/after and reject replacement, destruction, security
changes or unrelated drift. Do not use the normal deployment workflow because it also runs migrations.
Use existing images and bounded SQL/scheduler updates only. Independent review, merge and any later
application deployment remain separate from this implementation.

Sources: [Cloud SQL machine settings](https://docs.cloud.google.com/sql/docs/postgres/instance-settings),
[shared buffer defaults](https://docs.cloud.google.com/sql/docs/postgres/flags),
[Cloud Run job billing](https://cloud.google.com/run/pricing),
[budget API](https://docs.cloud.google.com/billing/docs/reference/budget/rest/v1/billingAccounts.budgets).
The [operations runbook](../operations/preprod-cost-controls.md) records checks and rollback.
The separate private execution report records exact telemetry windows, SKU prices and outcomes.

### Final review clarification

The Owner's final acceptance boundary is infrastructure/finance only. Observed Studio HTTP 409/422
remain separate application defects; full Studio and generation-worker acceptance is unverified.
They do not authorize an application repair or another SQL resize. The updated
[operations runbook](../operations/preprod-cost-controls.md#final-financial-review-and-acceptance-boundary-2026-11-29)
records the corrected monthly SKU/free-tier forecast and evaluated on-demand research alternatives.
No additional availability/security tradeoff or cleanup deletion was activated. The lowest supported
estimate with current capabilities and observed minimal activity is ILS 333.04/month with ordinary
account allowances (356.00 if those allowances are unavailable); this is a forecast, not a closed bill.
