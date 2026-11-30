# ST-01 private Qwen runtime delivery — 30 November 2026

Status: backend/configuration changes for review; **not a working deployed Studio
flow, not independent acceptance, not ST-01 DONE**. No cloud resource or shared DB
was changed. UI remains with ChatGPT. No legacy Google adapter/API/reader was removed.

## Exact baseline and observed candidates

This branch starts at PR203 `9f780476b336a43802e619c1124c9ee15ba8dac1` in an
independent local checkout. Live GitHub readback on 30 November confirmed that PR
HEAD, open Draft PR203, and `jewelai-v2` at
`5a6eab430fbfe1b0d50d82c6347a0e966eddf86c`. PR192 remains open at `c1941e8a`,
PR193 at `8705701a`; neither was imported. Issue204 explicitly defers broad
Knowledge versioning, but does not authorize fabricated Knowledge2 bindings.

The repository's [original installation](llm-lab.md) is a **historical** snapshot.
Read the Owner's later [R3 configuration report](https://drive.google.com/file/d/1tOQRhsx0pa_5AfHiH0uWQoPZ59w3f-sM/view)
and [R4 4B/1.7B comparison](https://drive.google.com/file/d/1mr8aOYt6K5-2EJYL18Z3fejBXNdALmIb/view).
These reports establish historical installation/testing, not today's guest state:

- Qwen3-1.7B Q4_K_M: SHA256
  `d2387ca2dbfee2ffabce7120d3770dadca0b293052bc2f0e138fdc940d9bc7b5`.
- Qwen3-4B Q4_K_M: SHA256
  `7485fe6f11af29433bc51cab58009521f205840f5b4ae3a32fa7f92e8534fdf5`, retained at
  `/opt/jewelai-llm-lab/research/qwen3-4b-r4-20261120/models/Qwen3-4B-Q4_K_M.gguf`.
- Both used llama.cpp b12110; server SHA256
  `eaf9c1c664cc0ae1f4dea4b171bb91aac8409fcfea0574c9b6bcc93792ce2400`.
- R4 used **e2-standard-2, 2 vCPU/8 GiB**, not the original e2-medium. It temporarily
  allowed 5 GiB service memory, with approximately 4.60 GiB RSS for 4B. Original
  3 GiB service limits were not qualified for 4B. Do not switch its model path blindly.
- R3 explicitly found no product-qualified configuration: semantic finalist 0/24
  fully usable, p50 60.935s / p95 103.408s. R4 OWNER dialogue responses were usable
  in 20/48 cases for both models; p50/p95 15.50/37.68s (1.7B), 53.86/125.02s (4B).
  These are different research contracts, not current ST-01 first-turn tests.
- R4's last cloud read was TERMINATED on 20 November, with subsequent guest state
  unverified. Enabled systemd startup is not proof of always-on VM availability.

No replacement model is selected by this patch. The Owner-reported current 1.7B
117s semantic / roughly 100s reply evidence disqualifies **that serving configuration**
for the 60s HTTP route. The historical 4B evidence does not justify replacing it.
Neither a shorter timeout nor constrained JSON proves improved semantic quality.

## Changed executable behavior

`settings.py` reads explicit timeout, meaning-token and reply-token limits. Each
HTTP inactivity timeout must be finite, positive and at most 20s (previously 90s
by default); meaning defaults to 512 tokens and reply to 192. Two normal blocking
inference waits therefore leave budget for SO/DB/validation under the unchanged
60s Cloud Run request timeout. **httpx timeouts are inactivity limits, not a hard
whole-turn deadline**; slow chunk delivery, database work and CPU work still require
measured end-to-end qualification. No claim of a guaranteed 60s success is made.

The adapter asks llama.cpp for the existing semantic DTO's JSON structure, leaving
model interpretation primary. Parser candidates are never sent to it. Server IDs
and spans remain server-owned; typed validation, source/Matrix arbitration, tenant
checks, CAS and reply critical checks still execute. Invalid output still produces
explicit degraded delivery. The new sampling snapshot labels this profile unqualified.

Ambient HTTP proxy variables are ignored so private raw text cannot be routed
through an environment proxy. Literal RFC1918/ULA or local operator loopback
addresses are accepted; reserved documentation ranges are rejected. `K_SERVICE`
rejects loopback in Cloud Run. No Google fallback is introduced. Legacy Google
Text Intake remains independently configured and compatible.

## Deployment wiring and safe connectivity plan (NOT APPLIED)

`infra/terraform/preprod/qwen.tf` adds nullable `st01_qwen`; default null injects
no variables and creates no resources. A supplied object injects all required
ST01 variables into the API and uses Direct VPC egress. If STT is enabled, the API
keeps its existing caller network/subnet; switching it to the lab's default VPC
is rejected. The capacity precondition requires maximum API concurrency across
instances to fit verified Qwen serving slots. This is conservative: do not simply
claim 200 slots to satisfy today's 5 × 40 API defaults. A one-slot lab needs an
explicitly reviewed API-capacity change or separately qualified runtime capacity.

No endpoint/IP, serving capacity, IAM grant or firewall exception is guessed.
Activation requires the following concrete readbacks and a reviewed shared plan:

1. Read VM status, scheduling, machine type, no external IP, effective firewall,
   service account, service unit/drop-ins and current process arguments. Verify
   both artifact digests, `/health`, `/v1/models` and available `/props` using the
   authorized IAP SSH connection. Keep unrelated credentials and customer data
   out of evidence. Confirm exclusive use before inference; R4 recorded contention.
2. The lab currently specified by the Owner listens only at 127.0.0.1:8080 and
   has deny-all ingress/egress plus systemd loopback restrictions. An API env var
   or VPC attachment cannot make that listener reachable. First measure through
   an operator IAP forward. Do not put an IAP tunnel/process into Cloud Run.
3. If this VM is qualified, review a private-only guest listener (exact NIC address,
   not 0.0.0.0), corresponding systemd network restriction, and a TCP-only firewall
   exception limited to the API caller subnet and this VM, ahead of its priority
   1000 ingress deny. Keep IAP SSH and deny-all egress. Validate effective rules
   including hierarchical policies; do not broaden the default VPC's existing rules.
4. If STT caller VPC remains attached, review connectivity to the lab VPC without
   changing that interface: exact non-overlapping subnet routes/peering and scoped
   firewall source range. Verify no default-route export/NAT/public address or
   added model egress. These resources are **not implemented or applied** here:
   their actual network/IAM inputs could not be read. A private endpoint is still
   an outstanding infrastructure prerequisite, not delivered by this patch.
5. Verify continuous availability policy and absence of conflicting stop automation.
   Do not resize, install a model, enable a new service or turn off safety controls
   as an inference workaround. Recalculate always-on e2-standard-2 plus retained
   disk costs from current billing before approval; the old e2-medium $27.71/month
   figure is inapplicable. Account for CPU/memory limits and cold loading. There is
   no new service cost while `st01_qwen` remains null.
6. Run authenticated disposable-session RU/EN first turns with the real adapter,
   exact raw text and separate typed input, verifying committed facts, unresolved
   stone allocation, `origin=model`, elapsed total <60s, same POST replay and exact
   GET after process reload. Verify real OIDC/tenant boundaries and Studio display
   separately. A fallback HTTP201 is a **FAIL** for the positive-flow gate.
7. Review exact-head CI and independent acceptance before any protected deployment
   plan/apply. Rollback disables only `st01_qwen`/new network access; preserve all
   committed receipts, original sources and historical readers. Do not overwrite
   the shared deployment request as part of this local work.

Official wire/network references:
[llama.cpp server](https://github.com/ggml-org/llama.cpp/blob/master/tools/server/README.md),
[Cloud Run Terraform](https://registry.terraform.io/providers/hashicorp/google/latest/docs/resources/cloud_run_v2_service).
Pinned b12110 grammar execution still requires a real runtime test.

## Validation and remaining blockers

Baseline RED: 12 new config/address tests failed against unchanged production
code (12.99s): ignored limits, accepted Cloud Run loopback and reserved addresses.
Intermediate GREEN: 36 adapter/config tests passed (36.28s). Final results below.
Tests inject model transport and authentication; SQLite fixture Knowledge is NOT
live Knowledge2 qualification, OIDC, PostgreSQL or real inference proof.

Live preflight: **NOT RUN**. Compute connector requires reauthentication. Local
gcloud failed on credential-directory permissions. Authorized-device command was
rejected because approval is required and this session's policy is `never`.
No inference request was sent; no fabricated elapsed inference time is reported.
The coordinator was asked for current guest artifact evidence/authorized IAP access.

Provider-backed `terraform validate`: **BLOCKED** after offline init succeeded;
all three installed provider plugins failed their local startup handshake. No
cloud plan/apply ran. Native provider-free configuration tests, formatting and
repository invariant checks are reported separately; they are not a shared plan.

The isolated branch contains no Knowledge2 writer or new durable contract. The
PR203 test path still uses its existing binding machinery. A live qualified
Knowledge2 query/binding and production OIDC/Studio journey remain separate,
explicitly unproven integration boundaries; issue204 remains deferred.

## Reproduce focused local checks

Use the existing Python environment and force imports to this checkout (its
editable installation may otherwise point at another worktree):

```sh
export PYTHONPATH="$(python3 - <<'PY'
from pathlib import Path
print(':'.join(str(p.resolve()) for p in [Path('.'), Path('apps/api/src'), *sorted(Path('packages').glob('*/src'))]))
PY
)"
python3 -m pytest -c apps/api/pyproject.toml \
  apps/api/tests/test_conversation_qwen.py apps/api/tests/test_natural_turn.py \
  -k 'compact_qwen_wire or bad_semantic_source or all_inputs_share or test_conversation_qwen' -q
python3 infra/terraform/check_invariants.py
```

Run the committed native Terraform config cases without providers, remote state,
credentials or any cloud resource:

```sh
python3 - <<'PY'
from pathlib import Path
import shutil, subprocess, tempfile
root = Path(tempfile.mkdtemp(prefix='st01-qwen-tf-'))
shutil.copy('infra/terraform/preprod/qwen.tf', root / 'qwen.tf')
shutil.copy('infra/terraform/tests/qwen.tftest.hcl', root / 'qwen.tftest.hcl')
raise SystemExit(subprocess.call(['terraform', f'-chdir={root}', 'test', '-no-color']))
PY
```

No new Python dependency, testing platform, model service or catalog was installed.

## Final local results

- Focused adapter + persisted HTTP suite: **52 PASS / 0 FAIL / 0 SKIP**, 423.11s.
  Covers RU/EN text, dropdown, mixed input and edited transcript; committed State
  before reply, raw bytes, unresolved stone scope, replay/restart and tenant/CAS.
  JUnit: `/private/tmp/st01-qwen-final.xml`.
- A final grammar simplification keeps source exclusivity in the existing typed
  validator instead of composing `oneOf` with object properties on older llama.cpp.
  Final source was rechecked: **41 adapter/config tests PASS**, 83.27s, plus
  **2 RU/EN Qwen-wire → SO → persisted HTTP/reopen tests PASS**, 102.86s.
  JUnit: `/private/tmp/st01-qwen-adapter-final.xml` and
  `/private/tmp/st01-qwen-http-final.xml`. These overlap the 52; do not add counts.
- Native provider-free Terraform tests: **4 PASS** (disabled, private config,
  loopback rejection, excessive budget rejection).
- Ruff lint/format, Terraform formatting, repository infrastructure invariants,
  changed Markdown local links and diff whitespace: **PASS**.
- One pre-existing Starlette/AnyIO deprecation warning. PostgreSQL, real OIDC,
  live inference, hosted exact-head CI and browser E2E: **NOT TESTED**.
- No push, Draft PR update, merge, deployment, VM/service configuration, shared DB
  or catalog mutation. Source worktree remained clean. Deliver a local commit and
  patch from branch `fix/st01-qwen-private-runtime`, with exact PR203 parent above.
