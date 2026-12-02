# US-01 browser end-to-end acceptance

Scope: only the first meaningful natural-language turn (US-01), not follow-up clarifications, recommendations, corrections, approval, IFP, or image generation.

From `apps/web`: `npm ci && npm run test:e2e:us01`. Requires Google Chrome available to Playwright (`channel: chrome`), or set `JEWELAI_CHROME_PATH` to a Chrome binary. Targets the authorized **preprod** endpoints only; no production changes. Creates a disposable Identity Platform user, then uses the actual Studio login, organization/project/session creation and first-turn UI. Four RU/EN positive/question scenarios assert the real model-backed API response, conservative Product State semantics, saved visible response, and exact content after browser reload. Logs never include credentials or tokens. User identity cleanup runs in `finally`; the isolated preprod tenant/session data is retained for traceability.

No mocked network/LLM responses. This suite uses a few real provider calls and should be explicitly triggered for US-01 acceptance, not added to every normal CI run. Do not broaden scenarios until the corresponding Story is implemented. A failure is not automatic evidence of a product defect: first distinguish test harness/environment failures from observable product behavior.
