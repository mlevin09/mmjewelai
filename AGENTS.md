# JewelAI V2 contributor instructions

Before editing, read ARCHITECTURE.md, docs/architecture/REPOSITORY_AUDIT.md and relevant specs/ADRs. Root README, Docker and Python packaging describe V1; preserve them and do not treat their claims as verified V2 behavior.

Before work, verify the live remote jewelai-v2 HEAD, working tree, relevant PR HEADs and dependencies. Continue an existing authorized PR on its branch; base new feature branches and Draft PRs on jewelai-v2. Preserve main, archive/v1 and legacy-v1 history and concurrent work.

## Scope and authority

Current explicit Owner decisions and approved assignments take precedence over this overview.

The active completion program is TEXT-ONLY: raw text → internal Parser → Dictionary/Knowledge → Matrix/Rules → canonical Product State → clarification/correction/re-enrichment → readable jewelry description → provider-neutral Internal Final Prompt. Structured Product State and versioned enrichment state remain authoritative; JewelAI owns first-pass understanding. Image generation/editing, provider adapters, workers and B3/B4 remain outside this completion scope.

Follow the single live C0 → C1 → F01–F07 backlog and acceptance gates. Professional Knowledge gaps are Owner-deferred: preserve records/decisions; no new catalog audit, rewrite, requalification or release. TEST-ONLY bindings do not qualify or activate professional Knowledge.

- [Working protocol: canonical EN and current addenda](https://docs.google.com/document/d/1gVVHWON3wE1WGTsw9LXoDdO2xAMFF58aats9ROtSiAc/edit?tab=t.lk8mkz2yubqt) owns role, startup, testing and delivery policy; archival tabs are historical evidence.
- [Single live backlog](https://docs.google.com/document/d/168r6pekANdZZjymQpGTIkP_3qv53VqAMSGSw9uxDbfg/edit) owns progress; supply evidence for authorized updates, with no parallel tracker or unverified acceptance.
- [Boundary Contract](https://docs.google.com/document/d/1TlwnXeWs9lGfARlH7C3e4ji5sT3B0jBXubsB-YKhVN0/edit) and [prompt contracts](specs/prompts/README.md) own technical constraints. Retrieve current relevant canonical sections; use archives only for historical questions. State inaccessible sources; use only verified requirements and never claim to have read unavailable material.

## Invariants

Use FastAPI, PostgreSQL, SQLAlchemy/Alembic, GCS assets and a provider-neutral Model Gateway. Justify new dependencies in writing; record architectural decisions in docs/adr with context, alternatives and consequences.

Keep domain/question selection deterministic. Prompts and model responses cannot define business rules or overwrite locked fields. Preserve source-backed facts, correct object ownership, LOCK/KEEP, confirmed values and authority, immutable history and provenance across the complete affected journey. Never invent gemstone dimensions/professional facts, silently accept recommendations or reinterpret unresolved conflicts. Use versioned schemas, dictionaries, roles, questions, rules and prompts. Obtain domain review before publishing production jewelry catalogs.

Keep secrets/customer assets out of Git; protect credentials and private user content in evidence. Store image bytes in object storage and metadata in PostgreSQL. Use existing test infrastructure: no real providers/live mutations without explicit authorization; the existing disposable-PostgreSQL gate must independently verify the target before destructive tests.

## Role-specific execution

Use existing [Risk-Based CI](tools/ci/README.md) and [ADR0045](docs/adr/0045-risk-based-pr-and-release-qualification.md) unchanged, including ownership, complete PR merge-base selection, coverage/guardrails, required checks, database safety and exact-SHA/manual qualification authority. Unknown ownership BLOCKS; PR PASS is not release qualification.

Load [functional development](.agents/skills/jewelai-functional-development/SKILL.md) for complete approved implementation/repair, investigation, decomposition, relevant tests and one coherent Draft PR. Stay within scope; report unrelated defects. New executable behavior requires meaningful unit tests, including negative cases. Documentation-only work needs content/link/diff checks, not invented application tests.

Load [independent acceptance](.agents/skills/jewelai-functional-acceptance/SKILL.md) for independent review, regression verification or functional acceptance in a separate read-only session using code, observed behavior and fresh exact-HEAD GitHub CI. Development cannot certify independent acceptance; green CI and developer reports are not functional acceptance. Keep implementation, acceptance, merge, deployment and user acceptance distinct.

New public/durable contracts, migrations, material semantics/architecture, release activation and deployment need Owner authority unless explicitly approved in the current task. State the exact missing decision/evidence; no repeated routine approval. Standard merge needs independent coordinator review and fresh exact-HEAD CI. Codex Development/Acceptance must not self-merge, enable auto-merge or deploy. Leave merge to the coordinator. PRs must explain changed behavior, validation and limitations.
