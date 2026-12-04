# ST-01 KB2 meaning/reply2

[Русский перевод](st01-kb2-conversation-v2.0.0.ru.md).

EN MASTER · Owner-authorized local candidate; no provider quality acceptance.
The provider-neutral internal model interface is unchanged. The versioned retained input
`jewelai.us01.first-turn/3.0.0` selects `jewelai.us01.meaning/2.0.0`, semantic proposal2,
and `jewelai.us01.reply/2.0.0`. Old records do not opt in or replay under these prompts.

Meaning receives original text, current committed State, current role/locale, explicit
widget selections and generic canonical field/lexical data. It does not receive Parser
answers. Up to64 typed proposals retain exact source quotes, owner, disposition and
optional group quotes. Numeric quantities require the actual stated scope/unit. No
center/side allocation, count, professional equivalence or default can be inferred.
Raw unsupported properties must remain proposals, not disappear. The server independently
checks source, KB2 normalization and canonical Matrix/type/protection before writing.

Reply receives the committed revision, candidate outcomes and exact KB2 binding. It must
acknowledge actual saved facts, distinguish unresolved requests and avoid unrelated
questions or confirmation/generation claims. A model draft has no State authority.
The server validates values, group associations, runtime identity and outcome; failed
validation emits a labeled deterministic fallback. MockTransport tests establish request
shape and typed retention only. ST-02 retains its separate reply1 prompt and governed
field/question/outcome interface.

Executable prompt text/schema: `conversation_qwen.py`; OpenAI reuses that boundary with
its bounded JSON transport. See [ADR0054](../../docs/adr/0054-kb2-only-input-and-neutral-stones.md).
