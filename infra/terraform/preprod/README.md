# JewelAI preproduction stack

This root stack mirrors the reviewed production topology while remaining isolated in the exact
`mmjewellai-preprod` project. It has its own `preprod/platform` GCS backend prefix,
`jewelai-preprod` resource names, GitHub Environments, domains, Identity Platform resources, runtime identities,
database, queue, Asset bucket, and monitoring resources. It cannot target production.

The preproduction regional baseline is `europe-west1`. Regional runtime and persistence resources
use that region, while the private Asset bucket uses the corresponding `EUROPE-WEST1` location.
Its backend bucket, Docker repository, GitHub WIF provider, and keyless deployer are provisioned by
the separate [`preprod-bootstrap`](../preprod-bootstrap/README.md) root; production bootstrap
resources are never reused.

Cloud SQL explicitly uses the `ENTERPRISE` edition because the reviewed `db-custom-*` tier is not
valid for PostgreSQL 16's default `ENTERPRISE_PLUS` edition.
The measured development baseline is ZONAL `db-custom-1-3840`; maintenance schedules use the
cost limits in [ADR 0050](../../../docs/adr/0050-preprod-cost-baseline.md). See the
[cost operations runbook](../../../docs/operations/preprod-cost-controls.md) for validation,
budget notifications and rollback. Security and durability settings retain the reviewed topology.
The API load-balancer backend uses the serverless NEG default timeout; Google Cloud rejects an
explicit non-default backend timeout for this backend type.

Use only the protected `Deploy preprod` workflow from an exact `jewelai-v2` SHA. The workflow
uses the single `preprod` GitHub Environment for both its plan and apply jobs, with a deployment
branch policy restricted to `jewelai-v2`. Reviewer and prevent-self-review gates are intentionally
not required for preproduction. It stores only redacted plan text in GitHub; the exact binary plan is
kept temporarily in the private state bucket and applied without re-planning.

Because the legacy default branch does not contain this workflow, GitHub cannot register its manual
dispatch endpoint. A reviewed change to `.github/preprod-deployment-request.json` is the
preproduction-only fallback trigger on `jewelai-v2`; the workflow binds deployment to that exact
pushed SHA and validates the request before cloud authentication. Manual dispatch remains available
if the workflow is later registered without changing the deployment contract. A reviewed retry
increments `request_id`; the request remains restricted to preproduction and initial external-DNS
mode.

## Authentication

Preproduction uses Google Cloud Identity Platform with an official Firebase Web SDK client and
email/password sign-in. Terraform initializes Identity Platform, registers the Firebase Web app,
enables email/password, and authorizes the exact preproduction web domain. The Firebase client
configuration is public configuration injected at container startup; it contains no server
credential. The API validates Firebase ID tokens for project `mmjewellai-preprod`, while PostgreSQL
organization membership remains the sole JewelAI authorization authority. Provider-level account
creation never grants membership or application permissions.

## Google provider

The stack requires this exact allowlist and passes it to the worker as
`GOOGLE_GENERATIVE_LANGUAGE_ALLOWED_MODELS`:

```text
gemini-3.1-flash-lite-image,gemini-3.1-flash-image,gemini-3-pro-image
```

It looks up the existing `jewelai-preprod-google-generative-language-api-key` Secret Manager
resource and mounts its latest enabled version as `GOOGLE_GENERATIVE_LANGUAGE_API_KEY`. Terraform
does not create the secret, read its value into state, or expose it in a plan. The protected
`GENERATION_PROFILES_JSON` configuration must contain at least one Google profile whose model is in
the exact allowlist. OpenAI configuration is independent and optional: leaving
`OPENAI_ALLOWED_MODELS` empty omits the OpenAI secret lookup, IAM binding, and worker credential
mount. When enabled, the stack looks up the existing `jewelai-preprod-openai-api-key` secret and
mounts its latest enabled version as `OPENAI_API_KEY`; Terraform never reads the value into state.

## IFP6 completion (preproduction only)

When the qualified Prompt Enrichment release is configured, the API also enables
the existing completion service with the immutable
[`preprod-no-defaults-1.0.0.json`](../../../data/completion/preprod-no-defaults-1.0.0.json)
registry. The API image already copies `data/` to `/app/data/`; the service pins the
registry's **domain-separated** `CompletionRegistry.sha256`, not its file checksum.
Startup rejects a missing, unapproved or mismatched registry.

The Owner's IFP6 activation directive authorizes conservative completion without
professional default values. This new registry has **zero default rules**; the
existing PROPOSED professional example remains unchanged and cannot activate.
No professional Smart Defaults are active. For rings, explicit NO may leave
center-stone dimensions, setting, cut and metal color unspecified, using the
existing `default_or_omit` contract (ADR0040). IFP6 preserves the immutable canonical
basis, lists omissions and prohibits invention. All other native blocking gaps,
conflicts and pending preservation consent retain their existing checks. This is
not a blanket completion override or approval of professional values.

The activation affects only the preproduction API. Worker/provider configuration,
production and the audited deployment/plan-binding mechanism are unchanged.
Migration0019 was already applied by deployment run42236683395; no manual migration
is required. Live Studio completion/reload/edit verification must still be recorded
after the independently reviewed configuration is deployed.

## Credential-free validation

```bash
terraform fmt -check -recursive infra/terraform
terraform -chdir=infra/terraform/preprod init -backend=false
terraform -chdir=infra/terraform/preprod validate
python3 infra/terraform/check_invariants.py
```

No local validation command applies infrastructure. See [../../RUNBOOK.md](../../RUNBOOK.md) for
protected environment setup, deployment, DNS handoff, and the bounded provider smoke test.

## ST-01 machine Qwen (disabled by default)

Optional `st01_qwen` configures only the API's existing Qwen adapter and private
VPC attachment; null preserves current behavior. It does not create or expose an
inference service. Model pins, measured capacity and private connectivity must be
verified first. Preserve the STT caller network when enabled. See the
[unapplied connectivity plan and evidence](../../../docs/operations/qwen-private-runtime.md)
for the 60s request budget, real-inference gates and remaining blockers. Legacy
Google Text Intake remains legacy code only, not wired into preprod API or Prompt Enrichment. Its text-understanding environment settings and Google API credential are removed from preprod API. Google image generation remains available through the separate worker and its own credential.
