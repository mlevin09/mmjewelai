# ADR 0056 — Fixed single-model Qwen pilot inside shared control

Implementation candidate for independent review. Activation and functional acceptance are separate.

## Decision

Preprod can deploy one approved Qwen registry entry while retaining the shared control authority from ADR 0049. Startup selection stays disabled. The fixed binding pins the registry and profile, exact private HTTPS origin, CA hash, one never-reused bearer version, host attestation hash and release epoch. The runtime has no model switch authority. Activation comes from the protected release handoff. A fixed request uses the same database fence and per-call lease checks as shared control. One fixed lease is admitted at a time. A timeout, dropped response or unconsumed body retains the lease even if Studio delivers a fallback. Subsequent phases and admissions fail closed until physical reconciliation. Expiry does not release that slot. Delivered replays remain independent of the current runtime; pending receipts retain their original runtime and input matches.

Use the existing VM and native llama.cpp HTTPS listener with a restricted credential. A separate controller, public listener, fallback provider and startup-only escape hatch were rejected. No schema migration is needed. A reserved audit identity in the append-only audit table prevents reuse of a bearer version even if the transition is interrupted.

## Protected rollout and rollback

1. Read back the current authority, unresolved leases and any incompatible pending receipts through existing authorized read access. Review the exact API candidate, model/build and host evidence, expected authority revision, operator and protected Terraform inputs. Keep the applied network foundation declared in every release. The preprod fixed input is absent by default.
2. Maintain the original IAP path. Prepare the current unit with the exact private listener, independently verify pinning, isolation and inactive lifecycle/slot mutation surfaces, and attach only existing numeric versions of the dedicated bearer and CA to the existing API identity. Deploy the reviewed binary before opening admission. The platform-authorized GET of `/v1/admin/runtime` offers an exact transport binding in the `X-JewelAI-Fixed-Transport` header after it checks the real API workload's TLS, absence-of-key rejection and authenticated model identity without inference.
3. Fixed mode uses the existing protected migration job with an isolated Python entrypoint and the same database principal. The default argument still runs the original Alembic upgrade. For the explicit `fixed-handoff`, supply the receipt bytes privately in `LLM_FIXED_RELEASE_RECEIPT_B64`. Terraform mounts two independently managed, read-only numeric versions at fixed paths: the exact receipt SHA-256 and the canonical one-operator list SHA-256. The job compares the submitted bytes and effective operator list to those mounts; Cloud Run execution overrides for arguments and environment variables cannot replace the mounts. Prepare the digest of the exact reviewed receipt separately for each phase, with the independently verified operator pin retained. The first receipt fences the row and returns its new revision and fence. The second binds that exact transition, independent physical quiescence and the API transport receipt before ready. The job uses only the canonical preprod Cloud SQL socket. No inference key or CA mount goes to that job. An interrupted transition stays fenced until a verified handoff completes.
4. On rollback fence first, close private admission and retire the previous bearer, drain and attest physical stop, and complete the exact rollback receipt to return to disabled. Disable fixed configuration together with the image rollback; this restores the original directly invoked Alembic entrypoint and removes both release pin mounts for compatibility with the previous image. Retain the startup guard, monotonic fence, audit and all receipts. Restore the lab's original loopback unit after private isolation.

Release eligibility still requires the approved operator identity, exact current control row readback, the existing protected lane's narrowly authorized override execution, separately pinned existing secret versions for the API and protected release job, and the existing VM's secure listener and route proofs. None are assumed from checked-in configuration. Real authenticated Studio-to-State acceptance must exercise first reply, clarification, correction, protected state and reload. No provider response or infrastructure readiness check qualifies that result.

## Protected workflow inputs

The existing protected `preprod` workflow uses its branch-bound Google workload
identity. Ordinary disabled releases leave `PREPROD_FIXED_QWEN_ENABLED` false
or unset and supply no GCP input version. Fixed releases set that existing
protected flag and dispatch with the reviewed exact SHA and a numeric
`qwen_input_version` from the dedicated preprod Secret Manager input resource
`jewelai-preprod-qwen-deployment-input`. A protected deployment operator must
first verify that this resource exists and the existing preprod deployer can
read the selected version. This workflow neither creates it nor changes IAM.

The private value contains an exact release SHA, environment, mode and inputs.
Fixed mode retains the verified singleton operator, model and host pins, and
numeric CA, bearer, receipt and operator digest references. The nonsecret model
profile is read from `infra/terraform/preprod/qwen-public-profile.json` at that
exact commit. Private values and the receipt bytes stay outside Git. The
migration job still reads the two independently mounted digest versions.

Plan and apply validate, canonicalize and hash the same protected inputs.
The fixed plan must contain the exact inputs and may update only the existing
API, Web, worker and their existing migration and maintenance workloads.
Updates may change only the workflow's immutable images, the named fixed Qwen
settings and mounts on API/migration, and the documented migration entrypoint.
All other configuration, including API ingress, VPC attachment, service
identity and other secret bindings, must compare equal. Unknown configuration
and state operations block before the plan is uploaded. Provider-generated
status fields are outside this configuration comparison. The review artifact lists resource actions without input
values. This fail-closed check does not add a manual apply checkpoint or enable
the separate exact-release qualification described in ADR 0045.

### First fence after retirement of the previous serving registry

If a deployment has already removed the previous provider route but the preprod
control row still records that legacy registry as ready, the first activation
receipt can bind its exact registry digest, serving profile and revision. The
protected receipt must include independent prior-route isolation, physical
quiescence and pending-receipt review. The transaction requires the matching
legacy ready audit record, rejects any remaining lease (even an expired one),
and moves the exact old row directly to the usual fenced switching state.
The old profile and original acknowledgement remain in the audit history.
A separately pinned finish still requires the real API-to-Qwen transport proof;
the retirement fields are never accepted on finish or rollback. The ordinary
disabled-start path retains its existing requirements.

### Lost first-phase acknowledgement

For an original fence executed by the updated entrypoint, the protected migration job can run
`recover-fixed-fence` with the original receipt bytes and both original numeric digest mounts.
The fence transaction records a second append-only identity derived from the receipt digest.
Recovery locks the same authority row and verifies the original revision, transition, actor,
target, credential reservation and unambiguous audit lineage. It returns the existing revision
and fence and makes no persistent changes. Old receipts without the digest audit record, changed
mounts and superseded or completed transitions cannot use this command. It supplies no drain or
transport evidence and cannot finish or cancel a transition.

The protected preprod workflow can review a separate mount-only rotation by exact commit. The
protected review binds the exact candidate SHA, the previous canonical configuration hash,
the successful preprod run and source commit, and all three live revisions and image digests.
The workflow checks the existing GitHub run and release tags against those pinned digests
before planning and applying. The
saved plan may update only the migration job's numeric receipt mount, and this workflow mode
does not execute the migration job. Invoke the release phase separately through the already
protected job entrypoint.

### Observe authority before the first fence

Use the existing protected exact-SHA dispatch with `observe_qwen_authority=true`.
For this stage only, leave `PREPROD_FIXED_QWEN_ENABLED` unset or false and store
`observer_id` and the SHA-256 of its canonical singleton operator list
(`operator_allowlist_sha256`) in the reviewed numeric GCP input version for observation mode. This does
not set the general operator list. The observer may read only the existing
authenticated `GET /v1/admin/llm` route, which supplies the real authority revision.
It cannot call the runtime diagnostics or activation endpoints. The API neither initializes the authority row nor starts its reconciliation loop in this mode. The product
profile and Qwen credentials remain absent, and this workflow stage does not
execute the migration job. Planning and applying both enforce this boundary.

Use the returned revision for the real reviewed first-fence receipt. Replace the
observation inputs with the complete fixed Qwen inputs in the normal protected
release. The normal fixed plan removes the temporary observer, and subsequent role
assignment, live private transport verification and protected fence and finish
take place under the original fixed release contract.

#### Review the exact observation plan before applying

Dispatch the existing `Deploy preprod` workflow on the exact protected
`jewelai-v2` SHA with `observe_qwen_authority=true` and
`apply_reviewed_observation=false`. This invocation builds and pushes the API,
Web and worker images from that checked-out source, verifies the registry
digests against the push results, and runs the complete guarded Terraform plan
using those digests. The apply job is skipped and neither mode runs the
migration job. The review artifact contains only resource addresses, actions,
and a receipt that pins source SHA, run/attempt, exact image references, protected
configuration hash, plan SHA-256 and private object generation. The binary
remains in the existing private state-bucket prefix.

After independent review, set the sanitized receipt as the protected preprod
variable `PREPROD_QWEN_OBSERVATION_PLAN_APPROVAL`. A separate manual dispatch
on the same SHA with both observation flags true verifies the completed prior
attempt and its skipped apply, requires the exact images to remain available,
and applies only the saved object generation with the matching SHA-256 and
configuration. It never rebuilds images or re-plans. It rechecks the full
observation guard and rejects plans older than one day. A successful apply
deletes the exact generation; unconsumed plans remain under the existing
one-day bucket lifecycle. A missing, expired or stale plan requires new review.

The workflow is registered on the default branch. The updated options are
usable only after the separately reviewed workflow changes reach the protected
`jewelai-v2` ref. This change does not modify branch, environment, workload
identity or existing release approval requirements.
