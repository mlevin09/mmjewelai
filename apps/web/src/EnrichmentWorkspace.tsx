import { useEffect, useMemo, useRef, useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { ApiClient, ApiError } from "./api";
import { FirstTurnPilot } from "./FirstTurnPilot";
import { NaturalTurnPilot } from "./NaturalTurnPilot";
import { VoiceRecorder } from "./VoiceRecorder";
import {
  decisions,
  EnrichmentClient,
  PendingKb2RetryRequired,
  PendingKb2StorageUnavailable,
  type CompletionView,
  type EnrichmentState,
  type StudioConversation,
  type FinalOutput,
  type Kb2Completion,
  type Kb2Question,
  type FirstTurnRead,
  type NaturalTurnRead,
  type NaturalTurnOptions,
  type Question,
} from "./enrichment";
import type { Session } from "./types";

export function EnrichmentWorkspace({
  api,
  principalScope,
  organizationId,
  sessionId,
}: {
  api: ApiClient;
  principalScope?: string;
  organizationId: string;
  sessionId: string;
}) {
  const navigate = useNavigate();
  const client = useMemo(
    () => new EnrichmentClient(api, organizationId, sessionId, principalScope),
    [api, organizationId, sessionId, principalScope],
  );
  const [session, setSession] = useState<Session | null>(null);
  const [snapshot, setSnapshot] = useState<StudioConversation | null>(null);
  const [pilot, setPilot] = useState(false);
  const [firstTurn, setFirstTurn] = useState<FirstTurnRead | null>(null);
  const [naturalTurn, setNaturalTurn] = useState<NaturalTurnRead | null>(null);
  const [naturalOptions, setNaturalOptions] =
    useState<NaturalTurnOptions | null>(null);
  const [naturalOptionsResolved, setNaturalOptionsResolved] = useState(false);
  const [legacyFirstTurnSupported, setLegacyFirstTurnSupported] =
    useState(false);
  const [final, setFinal] = useState<FinalOutput | null>(null);
  const [completionEnabled, setCompletionEnabled] = useState(false);
  const [completion, setCompletion] = useState<CompletionView | null>(null);
  const [kb2Completion, setKb2Completion] = useState<Kb2Completion | null>(
    null,
  );
  const [finalReason, setFinalReason] = useState("");
  const [error, setError] = useState("");
  const [correctionNotice, setCorrectionNotice] = useState("");
  const [nativeAnswerNotice, setNativeAnswerNotice] = useState<{
    target: string;
    text: string;
  } | null>(null);
  const [text, setText] = useState("");
  const [busy, setBusy] = useState(false);
  const [loading, setLoading] = useState(true);
  const [copyStatus, setCopyStatus] = useState("");
  const [partialAnswer, setPartialAnswer] = useState<string | null>(null);
  const [showHistory, setShowHistory] = useState(false);
  const [completedFrame, setCompletedFrame] = useState<string | null>(null);
  const [pieceCreating, setPieceCreating] = useState(false);
  const [guidedType, setGuidedType] = useState("");
  const [guidedMetal, setGuidedMetal] = useState("");
  const [guidedStone, setGuidedStone] = useState("");
  const [guidedStyle, setGuidedStyle] = useState("");
  const flight = useRef(false);
  const epoch = useRef(0);
  const log = useRef<HTMLOListElement>(null);
  const currentViewChosen = useRef(false);
  const ru = session?.locale === "ru";
  const t = (en: string, russian: string) => (ru ? russian : en);
  useEffect(() => {
    if (log.current) log.current.scrollTop = log.current.scrollHeight;
  }, [snapshot?.events.length]);

  async function refresh(
    currentEpoch = epoch.current,
    activeSession = session,
    openSavedPilot = !currentViewChosen.current,
  ) {
    if (currentEpoch !== epoch.current) return;
    const data = await client.read();
    if (currentEpoch !== epoch.current) return;
    const kb2 = data.state?.schema_version === "4.0.0" ? data.state : null;
    const openFirstTurn =
      openSavedPilot &&
      !kb2?.current_frame.native_cycle_id &&
      !client.hasPendingKb2Command();
    setSnapshot(data);
    setLoading(false);
    setFinal(null);
    setCompletion(null);
    setKb2Completion(null);
    setNaturalOptionsResolved(false);
    setLegacyFirstTurnSupported(false);
    if (
      activeSession?.artifacts.questions === "2.0.0" &&
      activeSession.artifacts.rules === "2.0.0"
    ) {
      try {
        // Existing schema1 receipts remain historical; schema2 is a separate reader.
        const saved = await client.naturalTurn();
        if (currentEpoch !== epoch.current) return;
        if (saved.schema_version === "2.0.0") {
          const options = await client.naturalOptions();
          if (currentEpoch !== epoch.current) return;
          setNaturalOptions(options);
          setNaturalOptionsResolved(true);
          setNaturalTurn(saved);
          if (openFirstTurn) {
            setPilot(true);
            return;
          }
        } else {
          setFirstTurn(saved);
          if (openFirstTurn) {
            setPilot(true);
            return;
          }
        }
      } catch (e) {
        if (currentEpoch !== epoch.current) return;
        if (!(e instanceof ApiError && e.status === 404)) throw e;
      }
      try {
        const options = await client.naturalOptions();
        if (currentEpoch !== epoch.current) return;
        setNaturalOptions(options);
        // US-01 is the primary entry for a fresh schema2 session. Wait for
        // options rather than presenting the legacy form or risking a schema1
        // submission before the authoritative contract has been resolved.
        if (!data.state && openSavedPilot && !currentViewChosen.current) {
          setPilot(true);
        }
      } catch (e) {
        if (currentEpoch !== epoch.current) return;
        if (!(e instanceof ApiError && e.status === 404)) throw e;
        // Explicit 404 means this deployment has only the historical schema1 pilot.
        // Do not conflate it with an in-flight schema2 options lookup.
        setLegacyFirstTurnSupported(true);
      } finally {
        if (currentEpoch === epoch.current) setNaturalOptionsResolved(true);
      }
    }
    if (kb2) {
      setCompletionEnabled(false);
      setFinalReason("");
      if (kb2.capabilities.complete) {
        try {
          const result = await client.currentKb2Completion();
          if (currentEpoch !== epoch.current) return;
          if (
            result.schema_version !== "4.0.0" ||
            result.current_frame.history_root_sha256 !==
              kb2.current_frame.history_root_sha256
          ) {
            setFinalReason("completion_invalidated");
            return;
          }
          setKb2Completion(result);
        } catch (e) {
          if (currentEpoch !== epoch.current) return;
          if (!(e instanceof ApiError && e.status === 409)) throw e;
          setFinalReason("completion_invalidated");
        }
      }
      return;
    }
    if (data.state?.schema_version === "3.0.0") {
      try {
        const current = await client.currentCompletion();
        if (currentEpoch !== epoch.current) return;
        setCompletionEnabled(true);
        setCompletion(current);
        setFinalReason("");
        return;
      } catch (e) {
        if (currentEpoch !== epoch.current) return;
        if (e instanceof ApiError && e.status === 404) {
          // The new opt-in route is absent on deployments with completion disabled.
          setCompletionEnabled(false);
        } else if (
          e instanceof ApiError &&
          e.status === 409 &&
          e.code === "completion_invalidated"
        ) {
          setCompletionEnabled(true);
          setFinalReason(e.code);
          return;
        } else {
          throw e;
        }
      }
    }
    const state = data.state?.schema_version === "3.0.0" ? data.state : null;
    const outputReady =
      state?.status === "final_output_ready" ||
      state?.status === "final_output_ready_with_unresolved";
    setFinalReason(
      data.state
        ? outputReady
          ? "Loading server output…"
          : "final_output_blocked"
        : "",
    );
    if (state && outputReady) {
      try {
        const output = await client.final(state);
        if (currentEpoch === epoch.current) {
          setFinal(output);
          setFinalReason("");
        }
      } catch (e) {
        if (currentEpoch !== epoch.current) return;
        if (e instanceof ApiError && e.status !== 401 && e.status !== 403)
          setFinalReason(e.code);
        else throw e;
      }
    }
  }
  useEffect(() => {
    let disposed = false;
    const current = ++epoch.current;
    void api
      .request<Session>(`/sessions/${sessionId}`, { organizationId })
      .then(async (data) => {
        if (disposed) return;
        setSession(data);
        await refresh(current, data);
      })
      .catch(() => {
        if (!disposed) {
          setSnapshot(null);
          setError(
            "Unable to open this Prompt Enrichment session. Check access and runtime availability.",
          );
        }
      })
      .finally(() => {
        if (!disposed) setLoading(false);
      });
    return () => {
      disposed = true;
      epoch.current++;
    };
    // The wrapper remounts on a scoped route change; refresh reads this exact client.
  }, [client]);

  async function perform(
    action: () => Promise<unknown>,
    clearText = false,
    onSaved?: () => void,
  ) {
    if (flight.current) return;
    flight.current = true;
    setBusy(true);
    setCompletedFrame(null);
    setError("");
    setCopyStatus("");
    setFinal(null);
    setCompletion(null);
    setKb2Completion(null);
    setFinalReason("Updating server output…");
    try {
      await action();
      if (clearText) setText("");
      await refresh();
      client.confirmKb2CommandPresented();
      onSaved?.();
    } catch (e) {
      setFinal(null);
      setError(
        e instanceof PendingKb2RetryRequired
          ? t(
              "Retry the previous action before sending a new one.",
              "Сначала повторите предыдущее действие.",
            )
          : e instanceof PendingKb2StorageUnavailable
            ? t(
                "Studio could not safely keep this action for retry. Nothing was sent.",
                "Не удалось сохранить действие для безопасного повтора. Ничего не отправлено.",
              )
            : e instanceof ApiError && e.status === 409
              ? t(
                  "The design changed or a decision still needs confirmation. Your input is kept here. Review the updated description before retrying.",
                  "Дизайн изменился или решение ещё требует подтверждения. Ваш ввод сохранён на экране. Проверьте актуальное описание и повторите попытку.",
                )
              : e instanceof ApiError
                ? e.status === 401 || e.status === 403
                  ? t(
                      "Your session needs attention. Sign in again or check your access.",
                      "Требуется повторный вход или проверка доступа.",
                    )
                  : e.status >= 500 || e.status === 408
                    ? t(
                        "Studio could not confirm whether your last action was saved. Your input is kept; check the current design or retry.",
                        "Не удалось подтвердить, сохранилось ли последнее действие. Ввод сохранён на экране; проверьте актуальный дизайн или повторите попытку.",
                      )
                    : t(
                        "The answer could not be saved. Your input remains available; retry after checking the connection.",
                        "Не удалось сохранить ответ. Введённый текст остаётся доступен; проверьте соединение и повторите попытку.",
                      )
                : t(
                    "Connection interrupted. Your latest input remains available; retry when the connection recovers.",
                    "Соединение прервано. Введённый текст сохранён на экране; повторите попытку после восстановления связи.",
                  ),
      );
      try {
        await refresh();
      } catch {
        // Preserve the last good snapshot; a network error must not erase the conversation UI.
        setError(
          t(
            "Could not refresh. Your saved conversation remains available; try again.",
            "Не удалось обновить. Сохранённая беседа доступна — повторите попытку.",
          ),
        );
      }
    } finally {
      flight.current = false;
      setBusy(false);
    }
  }
  async function submitClarification(
    state: EnrichmentState,
    question: Question,
    decision: "SELECT_OPTION" | "ACCEPT" | "REJECT" | "SKIP" | "UNKNOWN" | "",
    option: { value: string; label: string; option_id?: string } | undefined,
    value: string,
    note: string,
  ) {
    await perform(async () => {
      const hasDecision = Boolean(decision);
      let decisionCommitted = false;
      if (hasDecision) {
        await client.answer(
          state,
          question,
          decision as
            "SELECT_OPTION" | "ACCEPT" | "REJECT" | "SKIP" | "UNKNOWN",
          option,
        );
        decisionCommitted = true;
      }
      const written = [
        value.trim()
          ? `${question.question_kind === "NATIVE" ? question.native_question.text : question.offer.rendered_question}: ${value.trim()}`
          : "",
        note.trim(),
      ]
        .filter(Boolean)
        .join("\n");
      if (written) {
        // An answer may advance the server revision. Read the new head before
        // submitting any additional free text through the existing API.
        try {
          const fresh = hasDecision ? await client.read() : snapshot!;
          await client.send(session!, fresh, written);
          setPartialAnswer(null);
        } catch (e) {
          if (decisionCommitted) setPartialAnswer(written);
          throw e;
        }
      } else {
        setPartialAnswer(null);
      }
    });
  }

  async function newPiece() {
    if (flight.current || pieceCreating || !session) return;
    setPieceCreating(true);
    setError("");
    try {
      const created = await api.request<Session>(
        `/projects/${session.project_id}/sessions`,
        {
          organizationId,
          method: "POST",
          body: JSON.stringify({
            role_id: session.role_id,
            locale: session.locale,
          }),
        },
      );
      void navigate(
        `/organizations/${organizationId}/sessions/${created.session_id}`,
      );
    } catch {
      setError(
        t(
          "Could not create a new piece. This design has not been changed. Please retry.",
          "Не удалось создать новое изделие. Текущий дизайн не изменён. Повторите попытку.",
        ),
      );
    } finally {
      setPieceCreating(false);
    }
  }

  async function copyPrompt(prompt: string) {
    if (!prompt || flight.current) return;
    try {
      await navigator.clipboard.writeText(prompt);
      setCopyStatus(t("Copied", "Скопировано"));
    } catch {
      setCopyStatus(
        t(
          "Copy unavailable — select the text above.",
          "Копирование недоступно — выделите текст выше.",
        ),
      );
    }
  }
  if (loading)
    return (
      <main className="page" aria-busy="true">
        Loading conversation…
      </main>
    );
  if (!session || !snapshot)
    return (
      <main className="page">
        <p role="alert">{error || "Conversation unavailable."}</p>
        <Link to={`/organizations/${organizationId}`}>Back to projects</Link>
      </main>
    );
  // Do not flash the legacy guided form while a schema2 session's
  // authoritative first-turn options are still being fetched.
  if (
    !naturalOptionsResolved &&
    session.artifacts.questions === "2.0.0" &&
    session.artifacts.rules === "2.0.0" &&
    !snapshot.state &&
    !naturalTurn &&
    !firstTurn
  )
    return (
      <main className="page" aria-busy="true">
        {t(
          "Loading first-turn contract…",
          "Загружаем контракт первого сообщения…",
        )}
      </main>
    );
  if (pilot && naturalOptions && (naturalTurn || !firstTurn))
    return (
      <NaturalTurnPilot
        client={client}
        session={session}
        snapshot={snapshot}
        saved={naturalTurn}
        options={naturalOptions}
        clarificationAvailable={
          snapshot.state?.schema_version !== "4.0.0" ||
          !snapshot.state.current_frame.native_cycle_id
        }
        onClose={() => setPilot(false)}
        onViewCurrent={async () => {
          const current = epoch.current;
          await refresh(current, session, false);
          if (current !== epoch.current) return;
          currentViewChosen.current = true;
          setShowHistory(true);
          setPilot(false);
        }}
      />
    );
  if (pilot && !naturalOptionsResolved && !firstTurn)
    return (
      <main className="page" aria-busy="true">
        {t(
          "Loading first-turn contract…",
          "Загружаем контракт первого сообщения…",
        )}
      </main>
    );
  if (pilot && !naturalOptions && !firstTurn && !legacyFirstTurnSupported)
    return (
      <main className="page">
        <p role="alert">
          {t(
            "First-turn API is unavailable; reload or contact support.",
            "API первого сообщения недоступен; обновите страницу или обратитесь в поддержку.",
          )}
        </p>
        <button type="button" onClick={() => setPilot(false)}>
          {t("Back", "Назад")}
        </button>
      </main>
    );
  if (pilot)
    return (
      <FirstTurnPilot
        client={client}
        session={session}
        snapshot={snapshot}
        saved={firstTurn}
        onClose={() => setPilot(false)}
        onViewCurrent={async () => {
          const current = epoch.current;
          await refresh(current, session, false);
          if (current !== epoch.current) return;
          currentViewChosen.current = true;
          setShowHistory(true);
          setPilot(false);
        }}
      />
    );
  const s = snapshot.state?.schema_version === "3.0.0" ? snapshot.state : null;
  const kb2 =
    snapshot.state?.schema_version === "4.0.0" ? snapshot.state : null;
  // A saved first turn is not an initial command. Without a current frame,
  // do not save a generic Message that the server cannot apply as a correction.
  const savedTurnWithoutCorrection = kb2
    ? kb2.contract_profile !== "jewelai.kb2.native/1.0.0" ||
      !kb2.capabilities.correct
    : naturalTurn !== null && !s;
  const activeQuestion = s?.questions[0];
  const readyForFinal =
    s?.status === "final_output_ready" ||
    s?.status === "final_output_ready_with_unresolved";
  const unsavedDesignInput = [
    guidedType,
    guidedMetal,
    guidedStone,
    guidedStyle,
    text,
  ].some((value) => value.trim());
  const activeCompletion =
    completionEnabled && completion?.status === "FINAL" && completion.is_current
      ? completion.final_prompt
      : null;
  const kb2Final =
    kb2 &&
    kb2Completion?.status === "FINAL" &&
    kb2Completion.final_output?.source_frame.history_root_sha256 ===
      kb2.current_frame.history_root_sha256
      ? kb2Completion.final_output
      : null;
  const canComplete = Boolean(
    (kb2?.capabilities.complete || completionEnabled || readyForFinal) &&
    !unsavedDesignInput,
  );
  const finalConfirmed = kb2
    ? Boolean(kb2Final && kb2Final.readiness !== "BLOCKED")
    : completionEnabled
      ? Boolean(activeCompletion)
      : Boolean(
          completedFrame === s?.current_frame.history_root_sha256 &&
          canComplete &&
          final,
        );
  const promptText = kb2
    ? kb2Final?.prompt_text
    : completionEnabled
      ? activeCompletion?.prompt_text
      : final?.internal_final_prompt.prompt_text;
  const promptReadiness = kb2
    ? kb2Final?.readiness
    : completionEnabled
      ? activeCompletion?.readiness
      : final?.internal_final_prompt.readiness;
  // Schema2 receipts may commit a current brief before the older conversational
  // projection exists. Both panels must use the same saved current revision.
  const savedCurrentBrief = naturalTurn?.is_current_revision
    ? naturalTurn.current_brief
    : null;
  const currentDesignText =
    kb2?.description || s?.description.text || savedCurrentBrief;
  const fields = designFields(snapshot.revision.design);
  const known = fields.filter((f) => f.availability === "value");
  const unresolved = fields.filter((f) => f.availability !== "value");
  const dormant =
    s?.retained_base === "F"
      ? (s.native_frontier?.frontier_core.cause_states.filter(
          (c) => c.offer_state === "DORMANT" && c.status === "OPEN",
        ) ?? [])
      : [];
  return (
    <main className="page enrichment-page">
      <nav>
        <Link
          to={`/organizations/${organizationId}/projects/${session.project_id}`}
        >
          {t("Sessions", "Сессии")}
        </Link>{" "}
        / {session.role_id.replaceAll("_", " ")} ·{" "}
        {session.locale.toUpperCase()}
      </nav>
      <div className="design-hero">
        <div>
          <p className="eyebrow">
            {t("JEWELAI DESIGN STUDIO", "СТУДИЯ ДИЗАЙНА JEWELAI")}
          </p>
          <h1>{t("Design your piece", "Создайте своё украшение")}</h1>
          <p className="design-hero-subtitle">
            {t(
              "Describe the piece, choose its details and refine one current design brief.",
              "Опишите изделие, уточните параметры и получите одно актуальное описание.",
            )}
          </p>
        </div>
        <div className="piece-actions">
          <span className="studio-state">
            {s || kb2 || naturalTurn
              ? t("Piece in progress", "Изделие в работе")
              : t("New piece", "Новое изделие")}
          </span>
          <button
            type="button"
            className="new-piece-button"
            disabled={busy || pieceCreating}
            onClick={() => void newPiece()}
          >
            {pieceCreating
              ? t("Creating…", "Создаём…")
              : t("+ New Piece", "+ Новое изделие")}
          </button>
        </div>
      </div>
      {(firstTurn || naturalTurn) && (
        <button type="button" disabled={busy} onClick={() => setPilot(true)}>
          {t(
            "View saved first-turn reply",
            "Открыть сохранённый ответ первого сообщения",
          )}
        </button>
      )}
      {!snapshot.state &&
        !naturalTurn &&
        session.artifacts.questions === "2.0.0" &&
        session.artifacts.rules === "2.0.0" && (
          <button
            type="button"
            disabled={
              busy ||
              unsavedDesignInput ||
              !naturalOptionsResolved ||
              (!naturalOptions && !firstTurn && !legacyFirstTurnSupported)
            }
            onClick={() => setPilot(true)}
          >
            {t(
              "Open text-only first-turn pilot",
              "Открыть текстовый пилот первого сообщения",
            )}
          </button>
        )}
      {naturalTurn && !snapshot.state && (
        <section
          aria-label={t("Current saved design", "Текущий сохранённый дизайн")}
        >
          <h2>{t("Current saved design", "Текущий сохранённый дизайн")}</h2>
          <p style={{ whiteSpace: "pre-wrap" }}>{naturalTurn.current_brief}</p>
          <p>
            {t("Current revision", "Текущая ревизия")}:{" "}
            {naturalTurn.current_revision.revision_id}
          </p>
        </section>
      )}
      {correctionNotice && <p role="status">{correctionNotice}</p>}
      {kb2 && client.hasPendingKb2Command() && (
        <section
          className="alert"
          aria-label={t("Pending action", "Неподтверждённое действие")}
        >
          <p>
            {t(
              "Studio has not confirmed your last action. Retry it before sending another.",
              "Последнее действие не подтверждено. Повторите его, прежде чем отправлять новое.",
            )}
          </p>
          <button
            type="button"
            disabled={busy}
            onClick={() => void perform(() => client.retryPendingKb2())}
          >
            {t("Retry last action", "Повторить последнее действие")}
          </button>
        </section>
      )}
      {error && (
        <p role="alert" className="alert">
          {error}
        </p>
      )}
      {partialAnswer && (
        <section
          className="alert"
          aria-label={t(
            "Partially saved clarification",
            "Частично сохранённое уточнение",
          )}
        >
          <strong>
            {t(
              "The selected option was saved, but additional text may not be fully applied.",
              "Выбранный вариант сохранён, но дополнительный текст мог примениться не полностью.",
            )}
          </strong>
          <p>
            {t(
              "Check the updated design and message history before resending these details; do not repeat the option selection.",
              "Проверьте обновлённый дизайн и историю перед повторной отправкой деталей; не выбирайте тот же вариант повторно.",
            )}
          </p>
          <textarea
            aria-label={t(
              "Additional text to review",
              "Дополнительный текст для проверки",
            )}
            readOnly
            value={partialAnswer}
          />
          <button
            className="quiet"
            type="button"
            onClick={() => setPartialAnswer(null)}
          >
            {t("I reviewed these details", "Я проверил эти детали")}
          </button>
        </section>
      )}
      <div className="enrichment-grid" aria-busy={busy}>
        <section className="panel conversation-panel">
          <div className="conversation-heading">
            <div>
              <p className="eyebrow">{t("YOUR DESIGN", "ВАШ ДИЗАЙН")}</p>
              <h2>{t("Your piece", "Ваше изделие")}</h2>
            </div>
            <span className="conversation-saved">
              {t("Saved automatically", "Сохраняется автоматически")}
            </span>
          </div>
          <form
            className="guided-piece-form"
            onSubmit={(e) => {
              e.preventDefault();
              if (savedTurnWithoutCorrection) return;
              const payload = [
                guidedType.trim() ? `Jewelry type: ${guidedType.trim()}` : "",
                guidedMetal.trim() ? `Metal: ${guidedMetal.trim()}` : "",
                guidedStone.trim() ? `Center stone: ${guidedStone.trim()}` : "",
                guidedStyle.trim()
                  ? `Style and finish: ${guidedStyle.trim()}`
                  : "",
                text.trim(),
              ]
                .filter(Boolean)
                .join("\n");
              if (!payload) return;
              setCorrectionNotice("");
              let kb2Outcome: string | null = null;
              void perform(
                async () => {
                  const result = await client.send(session, snapshot, payload);
                  if (
                    kb2 &&
                    result &&
                    typeof result === "object" &&
                    "outcome" in result &&
                    typeof result.outcome === "string"
                  ) {
                    kb2Outcome = result.outcome;
                  }
                },
                false,
                () => {
                  if (kb2 && kb2Outcome !== "APPLIED") {
                    setCorrectionNotice(
                      kb2Outcome === "DEFERRED"
                        ? t(
                            "The requested change needs confirmation. Saved details have not changed.",
                            "Изменение требует подтверждения. Сохранённые параметры не изменились.",
                          )
                        : t(
                            "No design details changed. Review the current design.",
                            "Параметры изделия не изменились. Проверьте актуальный дизайн.",
                          ),
                    );
                    return;
                  }
                  setGuidedType("");
                  setGuidedMetal("");
                  setGuidedStone("");
                  setGuidedStyle("");
                  setText("");
                },
              );
            }}
          >
            <div className="guided-heading">
              <div>
                <p className="eyebrow">
                  {t("DESIGN DETAILS", "ПАРАМЕТРЫ ИЗДЕЛИЯ")}
                </p>
                <h3>
                  {t("Start with what you know", "Начните с того, что знаете")}
                </h3>
              </div>
              <span>{t("All fields optional", "Все поля необязательны")}</span>
            </div>
            <div className="guided-fields">
              <label>
                {t("Jewelry type", "Тип изделия")}
                <input
                  list="piece-type-suggestions"
                  value={guidedType}
                  disabled={busy}
                  onChange={(e) => setGuidedType(e.target.value)}
                  placeholder={t(
                    "e.g. wedding band",
                    "Например: обручальное кольцо",
                  )}
                />
                <datalist id="piece-type-suggestions">
                  <option value={t("Wedding band", "Обручальное кольцо")} />
                  <option value={t("Engagement ring", "Помолвочное кольцо")} />
                  <option value={t("Earrings", "Серьги")} />
                  <option value={t("Pendant", "Подвеска")} />
                  <option value={t("Bracelet", "Браслет")} />
                </datalist>
              </label>
              <label>
                {t("Metal", "Металл")}
                <input
                  list="metal-suggestions"
                  value={guidedMetal}
                  disabled={busy}
                  onChange={(e) => setGuidedMetal(e.target.value)}
                  placeholder={t("e.g. yellow gold", "Например: жёлтое золото")}
                />
                <datalist id="metal-suggestions">
                  <option value={t("Yellow gold", "Жёлтое золото")} />
                  <option value={t("White gold", "Белое золото")} />
                  <option value={t("Rose gold", "Розовое золото")} />
                  <option value={t("Platinum", "Платина")} />
                  <option value={t("Silver", "Серебро")} />
                </datalist>
              </label>
              <label>
                {t("Center stone", "Центральный камень")}
                <input
                  list="stone-suggestions"
                  value={guidedStone}
                  disabled={busy}
                  onChange={(e) => setGuidedStone(e.target.value)}
                  placeholder={t(
                    "e.g. no stone / oval diamond",
                    "Нет камня / овальный бриллиант",
                  )}
                />
                <datalist id="stone-suggestions">
                  <option
                    value={t("No center stone", "Без центрального камня")}
                  />
                  <option value={t("Round diamond", "Круглый бриллиант")} />
                  <option value={t("Oval diamond", "Овальный бриллиант")} />
                  <option
                    value={t(
                      "Emerald-cut diamond",
                      "Бриллиант изумрудной огранки",
                    )}
                  />
                  <option value={t("Ruby", "Рубин")} />
                  <option value={t("Sapphire", "Сапфир")} />
                </datalist>
              </label>
              <label>
                {t("Style and finish", "Стиль и отделка")}
                <input
                  list="style-suggestions"
                  value={guidedStyle}
                  disabled={busy}
                  onChange={(e) => setGuidedStyle(e.target.value)}
                  placeholder={t(
                    "e.g. minimal, polished",
                    "Минимализм, полировка",
                  )}
                />
                <datalist id="style-suggestions">
                  <option value={t("Minimalist", "Минимализм")} />
                  <option value={t("Classic", "Классика")} />
                  <option value={t("Vintage", "Винтаж")} />
                  <option value={t("Modern", "Современный")} />
                  <option value={t("Polished", "Полировка")} />
                  <option value={t("Matte finish", "Матовая отделка")} />
                </datalist>
              </label>
            </div>
            <label className="free-design-text">
              {t(
                "Describe your idea or changes in your own words",
                "Опишите идею или изменения своими словами",
              )}
              <textarea
                aria-label={t("Your message", "Ваше сообщение")}
                id="guided-design-description"
                disabled={busy}
                maxLength={2000}
                value={text}
                onChange={(e) => setText(e.target.value)}
                placeholder={t(
                  "What should the finished piece look and feel like?",
                  "Как должно выглядеть изделие? Какие детали важны?",
                )}
              />
            </label>
            <VoiceRecorder
              key={`${organizationId}:${sessionId}:${ru}`}
              api={api}
              organizationId={organizationId}
              sessionId={sessionId}
              language={ru ? "ru" : "en"}
              disabled={busy}
              onTranscript={(speech) =>
                setText((current) =>
                  [current.trim(), speech]
                    .filter(Boolean)
                    .join(" ")
                    .slice(0, 2000),
                )
              }
            />
            <button
              aria-describedby={
                savedTurnWithoutCorrection
                  ? "design-correction-unavailable"
                  : undefined
              }
              disabled={
                busy ||
                savedTurnWithoutCorrection ||
                ![guidedType, guidedMetal, guidedStone, guidedStyle, text].some(
                  (v) => v.trim(),
                )
              }
              type="submit"
            >
              {busy
                ? t("Updating your design…", "Обновляем дизайн…")
                : t("Update design", "Обновить дизайн")}
            </button>
            {savedTurnWithoutCorrection && (
              <p id="design-correction-unavailable" role="status">
                {t(
                  "The saved design is available to view, but Studio cannot save changes in this session right now. Your draft has not been sent.",
                  "Сохранённый дизайн можно посмотреть, но сейчас Studio не может сохранить изменения в этой сессии. Черновик не отправлен.",
                )}
              </p>
            )}
            <small>
              {t(
                "JewelAI interprets these details using the existing API. Saved values appear in the current design, not in a second copy.",
                "JewelAI обрабатывает данные через существующий API. Сохранённые значения появятся в актуальном описании.",
              )}
            </small>
          </form>
          <section
            className="living-design"
            aria-label={t(
              "Current design text",
              "Актуальное описание украшения",
            )}
          >
            <p className="eyebrow">
              {t("CURRENT VERSION", "АКТУАЛЬНАЯ ВЕРСИЯ")}
            </p>
            <h3>
              {t("Your design, updated", "Ваше украшение — актуальный текст")}
            </h3>
            <p className="living-design-text" aria-live="polite">
              {currentDesignText ||
                t(
                  "Start by describing your jewelry below. Your saved answers will be reflected here in one current description.",
                  "Опишите своё украшение ниже. Сохранённые ответы будут отражены здесь в одном актуальном описании.",
                )}
            </p>
          </section>
          <div className="history-controls">
            <button
              className="quiet"
              type="button"
              onClick={() => setShowHistory((value) => !value)}
            >
              {showHistory
                ? t("Hide history", "Скрыть историю")
                : t("Show history", "Показать историю")}{" "}
              ({snapshot.events.length})
            </button>
            <button
              className="quiet"
              type="button"
              onClick={() => setShowHistory(false)}
            >
              {t("Clear visible history", "Очистить экран от истории")}
            </button>
            <small>
              {t(
                "History stays saved to this piece. New Piece starts a separate design.",
                "История остаётся сохранённой в этом изделии. «Новое изделие» создаёт отдельный дизайн.",
              )}
            </small>
          </div>
          {showHistory && (
            <details className="conversation-history" open>
              <summary>
                {t(
                  "Saved messages and decisions",
                  "Сохранённые сообщения и решения",
                )}
              </summary>
              <ol
                ref={log}
                className="conversation-log"
                aria-label={t("Saved conversation", "Сохранённая беседа")}
              >
                {snapshot.events.map((e) => (
                  <li key={e.event_id} className={`conversation-${e.kind}`}>
                    <strong>
                      {e.kind === "user"
                        ? t("Your message", "Ваше сообщение")
                        : e.kind === "question"
                          ? t("Question", "Уточнение")
                          : t("Saved decision", "Сохранённое решение")}
                    </strong>
                    {e.text !== e.outcome && <p>{e.text}</p>}
                    {e.outcome && <span className="badge">{e.outcome}</span>}
                  </li>
                ))}
              </ol>
            </details>
          )}
          {kb2?.capabilities.clarify &&
            kb2.question &&
            !kb2.pending?.length && (
              <Kb2QuestionCard
                key={kb2.question.target}
                question={kb2.question}
                ru={ru}
                busy={busy}
                notice={
                  nativeAnswerNotice?.target === kb2.question.target
                    ? nativeAnswerNotice.text
                    : ""
                }
                answer={(decision, content, option, mixed) => {
                  const question = kb2.question!;
                  setNativeAnswerNotice(null);
                  void perform(async () => {
                    const result = await client.answerKb2(kb2, content, {
                      decision,
                      question_id: question.id,
                      ...(option ? { selected_option_id: option } : {}),
                    });
                    if (
                      result &&
                      typeof result === "object" &&
                      "outcome" in result &&
                      result.outcome === "CLARIFY"
                    ) {
                      setNativeAnswerNotice({
                        target: question.target,
                        text: mixed
                          ? t(
                              "Nothing was saved. Which answer did you mean: the selected option or what you typed? Keep just the one you want and send it again.",
                              "Ничего не сохранено. Какой ответ вы имели в виду: выбранный вариант или введённый текст? Оставьте один ответ и отправьте его снова.",
                            )
                          : t(
                              "Nothing was saved. Choose a listed value or clarify your answer and send it again.",
                              "Ничего не сохранено. Выберите значение из списка или уточните ответ и отправьте его снова.",
                            ),
                      });
                    }
                  });
                }}
              />
            )}
          {kb2?.capabilities.clarify &&
            kb2.pending?.map((change) => (
              <section
                key={change.offer_id}
                className="clarification-area"
                aria-label={t(
                  "Confirm protected change",
                  "Подтвердите защищённое изменение",
                )}
              >
                <p>
                  {label(change.target)}: {display(change.value)}
                </p>
                <button
                  type="button"
                  disabled={busy}
                  onClick={() =>
                    void perform(
                      () =>
                        client.answerKb2(
                          kb2,
                          t("Accept this change", "Принять изменение"),
                          {
                            decision: "ACCEPT",
                            offer_id: change.offer_id,
                          },
                        ),
                      true,
                    )
                  }
                >
                  {t("Accept this change", "Принять изменение")}
                </button>
                <button
                  type="button"
                  disabled={busy}
                  onClick={() =>
                    void perform(
                      () =>
                        client.answerKb2(
                          kb2,
                          t(
                            "Keep the saved detail",
                            "Оставить сохранённый параметр",
                          ),
                          {
                            decision: "REJECT",
                            offer_id: change.offer_id,
                          },
                        ),
                      true,
                    )
                  }
                >
                  {t("Keep the saved detail", "Оставить сохранённый параметр")}
                </button>
              </section>
            ))}
          {s && activeQuestion && (
            <section
              className="clarification-area"
              aria-label={t("Design questions", "Вопросы о дизайне")}
            >
              <div className="clarification-heading">
                <span className="eyebrow">
                  {t("HELP US REFINE YOUR DESIGN", "ДАВАЙТЕ УТОЧНИМ ДЕТАЛИ")}
                </span>
                <span className="question-count">
                  {s.questions.length} {t("open", "открыто")}
                </span>
              </div>
              <QuestionCard
                q={activeQuestion}
                busy={busy}
                ru={ru}
                submit={(decision, option, value, note) =>
                  void submitClarification(
                    s,
                    activeQuestion,
                    decision,
                    option,
                    value,
                    note,
                  )
                }
              />
              {s.questions.length > 1 && (
                <details className="more-questions">
                  <summary>
                    {t("Other questions", "Другие вопросы")} (
                    {s.questions.length - 1})
                  </summary>
                  {s.questions.slice(1).map((q) => (
                    <QuestionCard
                      key={
                        q.question_kind === "NATIVE"
                          ? q.native_question.clarification_id
                          : q.offer.offer_id
                      }
                      q={q}
                      busy={busy}
                      ru={ru}
                      submit={(decision, option, value, note) =>
                        void submitClarification(
                          s,
                          q,
                          decision,
                          option,
                          value,
                          note,
                        )
                      }
                    />
                  ))}
                </details>
              )}
            </section>
          )}
          {kb2?.capabilities.resume &&
            kb2.resumable?.map((cause) => {
              const action =
                cause.resume_kind === "KEEP_RELEASE"
                  ? t(
                      "Reopen protected change",
                      "Вернуться к защищённому изменению",
                    )
                  : t("Reopen clarification", "Вернуться к уточнению");
              return (
                <button
                  type="button"
                  className="quiet"
                  key={`${cause.resume_kind}:${cause.cause_id}`}
                  disabled={busy}
                  onClick={() =>
                    void perform(() => client.resumeKb2(kb2, cause, action))
                  }
                >
                  {action}: {label(cause.target)}
                </button>
              );
            })}
          {dormant.map((c) => (
            <button
              className="quiet"
              key={c.cause_id}
              disabled={busy}
              onClick={() => void perform(() => client.resume(s!, c.cause_id))}
            >
              {t("Reopen clarification", "Вернуться к уточнению")}:{" "}
              {c.availability_target_ref.concrete_target.replaceAll("_", " ")}
            </button>
          ))}
          {s?.protection_projection.pending_requests
            .filter((p) => p.status === "RECONFIRMATION_REQUIRED")
            .map((p) => (
              <button
                className="quiet"
                key={p.intent_id}
                disabled={busy}
                onClick={() =>
                  void perform(() => client.resume(s, p.intent_id, true))
                }
              >
                {t(
                  "Reopen protected change",
                  "Вернуться к защищённому изменению",
                )}
              </button>
            ))}
          {s?.continuation_enabled && !s.extension_profile && (
            <button
              className="quiet"
              disabled={busy}
              onClick={() => void perform(() => client.admit(s))}
            >
              {t(
                "Continue with protected changes",
                "Продолжить с защитой изменений",
              )}
            </button>
          )}
        </section>
        <aside
          className="panel design-result"
          aria-label={t("Current design", "Текущий дизайн")}
        >
          <p className="eyebrow">
            {t("YOUR CURRENT BRIEF", "АКТУАЛЬНОЕ ОПИСАНИЕ")}
          </p>
          <h2>
            {t(
              "Design details and final prompt",
              "Параметры и итоговый промпт",
            )}
          </h2>
          <p role="status">
            {s
              ? label(s.status)
              : kb2 || savedCurrentBrief
                ? t("First message saved", "Первое сообщение сохранено")
                : t(
                    "Waiting for your first message",
                    "Ожидается первое сообщение",
                  )}
          </p>
          {!known.length && !currentDesignText && (
            <p>
              {t(
                "No accepted characteristics yet.",
                "Принятых характеристик пока нет.",
              )}
            </p>
          )}
          <details className="saved-parameters">
            <summary>
              {t("Saved parameters", "Сохранённые параметры")} ({known.length})
            </summary>
            <dl className="design-facts">
              {known.map((f) => (
                <div key={f.path}>
                  <dt>{label(f.path)}</dt>
                  <dd>
                    {display(f.value)}{" "}
                    <small>
                      {f.origin}{" "}
                      {f.confirmed ? " · confirmed" : " · unconfirmed"}{" "}
                      {f.locked ? " · LOCK" : ""}
                    </small>
                  </dd>
                </div>
              ))}
            </dl>
          </details>
          {s?.protection_projection.roots.length ||
          known.some((f) => f.locked || f.confirmed) ? (
            <div className="design-notice">
              {t(
                "Confirmed and protected choices are preserved as you continue.",
                "Подтверждённые и защищённые решения сохраняются при продолжении беседы.",
              )}
            </div>
          ) : null}
          <details>
            <summary>
              {t(
                "Unknown / unresolved / not specified",
                "Неизвестное / неразрешённое / не указанное",
              )}
            </summary>
            <ul>
              {unresolved.map((f) => (
                <li key={f.path}>
                  {label(f.path)}:{" "}
                  {f.availability === "missing"
                    ? t("Not specified", "Не указано")
                    : f.availability}
                </li>
              ))}
            </ul>
            {s?.native_frontier?.frontier_core.cause_states
              .filter((c) => c.status === "OPEN")
              .map((c) => (
                <p key={c.cause_id}>
                  {c.availability_target_ref.concrete_target}: {c.status} /{" "}
                  {c.offer_state}
                </p>
              ))}
          </details>
          {((kb2?.capabilities.complete &&
            !kb2.question &&
            !kb2.pending?.length) ||
            (s && (s.questions.length === 0 || readyForFinal))) && (
            <section
              className="finish-design"
              aria-label={t("Finish your prompt", "Завершение промпта")}
            >
              <h3>
                {t("Anything else to add?", "Хотите добавить что-нибудь ещё?")}
              </h3>
              <p>
                {t(
                  "You can refine the design again, or finish with the details you know. Unspecified characteristics stay unspecified; no defaults are invented.",
                  "Вы можете снова уточнить дизайн или завершить его с известными характеристиками. Неуказанные значения остаются неуказанными — без значений по умолчанию.",
                )}
              </p>
              <div className="finish-design-actions">
                <button
                  type="button"
                  className="quiet"
                  onClick={() => {
                    if (kb2) {
                      void perform(() => client.completeKb2(kb2, "YES"));
                    } else if (completionEnabled && s) {
                      void perform(() => client.complete(s, "YES"));
                    } else {
                      setCompletedFrame(null);
                    }
                    document
                      .getElementById("guided-design-description")
                      ?.focus();
                  }}
                >
                  {t("Yes, add details", "Да, добавить детали")}
                </button>
                <button
                  type="button"
                  disabled={busy || unsavedDesignInput || finalConfirmed}
                  onClick={() => {
                    if (kb2) {
                      void perform(() => client.completeKb2(kb2, "NO"));
                    } else if (completionEnabled && s) {
                      void perform(() => client.complete(s, "NO"));
                    } else if (s) {
                      setCompletedFrame(s.current_frame.history_root_sha256);
                    }
                  }}
                >
                  {t("No, I'm finished", "Нет, больше нечего добавить")}
                </button>
              </div>
              {unsavedDesignInput && (
                <p className="question-help">
                  {t(
                    "Save your entered details before finishing.",
                    "Сначала сохраните введённые детали, затем завершите работу.",
                  )}
                </p>
              )}
              {!kb2 &&
                !completionEnabled &&
                s &&
                completedFrame === s.current_frame.history_root_sha256 &&
                !readyForFinal && (
                  <p role="status" className="finish-blocked">
                    {t(
                      "You have no more details to add, but the server still reports an unresolved blocking decision. Answer, skip, or mark remaining questions unknown where permitted. JewelAI cannot issue its authoritative final prompt yet.",
                      "Вы больше не хотите ничего добавлять, но сервер сообщает о нерешённом обязательном вопросе. Ответьте, пропустите или отметьте «Не знаю», если это разрешено. Итоговый промпт пока нельзя выдать.",
                    )}
                  </p>
                )}
              {finalConfirmed && (
                <p role="status" className="finish-complete">
                  {t(
                    "Prompt Enrichment complete for this design. The server-generated final prompt is below.",
                    "Улучшение описания завершено. Ниже итоговый промпт, сформированный сервером.",
                  )}
                </p>
              )}
            </section>
          )}
          <h3>
            {finalConfirmed
              ? t("Final prompt", "Итоговый промпт")
              : t("Prompt preparation", "Подготовка промпта")}
          </h3>
          {finalConfirmed && promptText ? (
            <>
              <p className="final-readiness">
                {humanReadiness(promptReadiness ?? "READY", ru)}
              </p>
              <textarea
                aria-label="Internal Final Prompt"
                className="final-prompt"
                readOnly
                value={promptText}
              />
              <button
                className="quiet"
                type="button"
                onClick={() => void copyPrompt(promptText)}
              >
                {t("Copy full prompt", "Копировать весь промпт")}
              </button>
              <span role="status">{copyStatus}</span>
              {activeCompletion && (
                <details className="evidence-details">
                  <summary>
                    {t("AI defaults and sources", "AI-параметры и источники")}
                  </summary>
                  <p>
                    {t(
                      "Suggestions are marked separately from your own decisions.",
                      "Предложения AI обозначены отдельно от ваших решений.",
                    )}
                  </p>
                  <ul>
                    {activeCompletion.effective_parameters.map((parameter) => (
                      <li key={parameter.concrete_target}>
                        <strong>{label(parameter.concrete_target)}</strong>:{" "}
                        {display(parameter.value)} —{" "}
                        {sourceOrigin(
                          activeCompletion.parameter_sources[
                            parameter.concrete_target
                          ]?.origin,
                        )}
                      </li>
                    ))}
                    {activeCompletion.omitted_targets.map((target) => (
                      <li key={`omitted-${target}`}>
                        {label(target)}: {t("not specified", "не указано")}
                      </li>
                    ))}
                  </ul>
                  {activeCompletion.assumptions.length > 0 && (
                    <>
                      <p>
                        {t(
                          "AI assumptions are suggestions, not confirmed user choices.",
                          "Предположения AI — предложения, а не подтверждённые решения пользователя.",
                        )}
                      </p>
                      <ul>
                        {activeCompletion.assumptions.map((assumption) => (
                          <li key={assumption.target_path}>
                            <strong>{label(assumption.target_path)}</strong>:{" "}
                            {display(assumption.proposed_value)}
                            {" — AI_DEFAULT · "}
                            {assumption.rule_id} ({assumption.rule_version})
                            {": "}
                            {assumption.rationale}
                          </li>
                        ))}
                      </ul>
                    </>
                  )}
                </details>
              )}
            </>
          ) : (
            <p>
              {completionEnabled
                ? t(
                    "Answer No to complete the design, or Yes to refine it. The server decides whether the final prompt can be issued.",
                    "Ответьте «Нет» для завершения или «Да» для уточнений. Сервер проверит готовность итогового промпта.",
                  )
                : readyForFinal
                  ? t(
                      "The design is ready. Confirm that you have no more additions to see the final prompt.",
                      "Дизайн готов. Подтвердите, что больше нечего добавить, чтобы увидеть итоговый промпт.",
                    )
                  : friendlyFinalStatus(finalReason, ru)}
            </p>
          )}
          <details className="evidence-details">
            <summary>
              {t("Why these design details?", "Откуда взялись детали дизайна?")}
            </summary>
            <p>
              {t(
                "These values come from your conversation. Unconfirmed details can still be changed.",
                "Эти характеристики взяты из беседы. Неподтверждённые детали можно изменить.",
              )}
            </p>
            <ul>
              {known.map((f) => (
                <li key={f.path}>
                  <strong>{label(f.path)}</strong>: {display(f.value)} —
                  {f.confirmed
                    ? t(" confirmed", " подтверждено")
                    : t(" not confirmed", " не подтверждено")}
                  {f.locked ? t(" (protected)", " (защищено)") : ""}
                </li>
              ))}
              {s?.protection_projection.roots.map((r, i) => (
                <li key={i}>
                  <strong>
                    {t("Preserved request", "Сохранённое пожелание")}
                  </strong>
                  : {r.source_wording}
                </li>
              ))}
            </ul>
          </details>
        </aside>
      </div>
    </main>
  );
}

function sourceOrigin(value: unknown): string {
  return typeof value === "string" ? value : "explicit";
}

type GuidedClarificationKind = "shape" | "dimensions" | "general";

function guidedClarificationKind(q: Question): GuidedClarificationKind {
  if (q.question_kind !== "NATIVE") return "general";
  if (q.native_question.semantic_question_id === "CENTER_STONE_DIMENSIONS")
    return "dimensions";
  const wording = q.native_question.text.toLowerCase();
  if (
    /(?:length|width|depth|dimensions?|размер|длин|ширин|глубин)/i.test(
      wording,
    ) &&
    /(?:cent(?:er|re)[ -]stone|central stone|центральн)/i.test(wording)
  )
    return "dimensions";
  if (
    /(?:shape|форм|cut|огранк)/i.test(wording) &&
    /(?:stone|камн)/i.test(wording)
  )
    return "shape";
  return "general";
}

function QuestionCard({
  q,
  busy,
  ru,
  submit,
}: {
  q: Question;
  busy: boolean;
  ru: boolean;
  submit: (
    decision: "SELECT_OPTION" | "ACCEPT" | "REJECT" | "SKIP" | "UNKNOWN" | "",
    option: { value: string; label: string; option_id?: string } | undefined,
    value: string,
    note: string,
  ) => void;
}) {
  const [choice, setChoice] = useState("");
  const [value, setValue] = useState("");
  const [note, setNote] = useState("");
  const [lengthMm, setLengthMm] = useState("");
  const [widthMm, setWidthMm] = useState("");
  const [depthMm, setDepthMm] = useState("");
  const [validationError, setValidationError] = useState("");
  const kind = guidedClarificationKind(q);
  const native = q.question_kind === "NATIVE" ? q.native_question : null;
  const allowed = native
    ? decisions(native)
    : q.question_kind === "KEEP_RELEASE"
      ? q.offer.allowed_decisions
      : [];
  const options =
    native && allowed.includes("SELECT_OPTION") ? native.options : [];
  const labels: Record<string, string> = {
    ACCEPT: ru ? "Принять" : "Accept",
    REJECT: ru ? "Отклонить" : "Reject",
    SKIP: ru ? "Пропустить" : "Skip",
    UNKNOWN: ru ? "Не знаю" : "I don't know",
  };
  const selectedOption = options.find(
    (o) => (o.option_id ?? o.value) === choice,
  );
  const selectedDecision = selectedOption ? "SELECT_OPTION" : choice;
  const measurements = [lengthMm, widthMm, depthMm];
  const dimensionText = measurements.some((v) => v.trim())
    ? `${ru ? "Центральный камень" : "Center stone"} ${measurements.map((v) => Number(v.replace(",", ".")).toLocaleString("en-US", { useGrouping: false, maximumSignificantDigits: 21 })).join(" x ")} ${ru ? "мм" : "mm"}`
    : "";
  const enteredValue = kind === "dimensions" ? dimensionText : value;
  const canSend = Boolean(
    (selectedDecision &&
      allowed.includes(
        selectedDecision as
          "SELECT_OPTION" | "ACCEPT" | "REJECT" | "SKIP" | "UNKNOWN",
      )) ||
    enteredValue.trim() ||
    note.trim(),
  );
  return (
    <section className="clarification-card">
      <h3>
        {q.question_kind === "KEEP_RELEASE"
          ? q.offer.rendered_question
          : q.native_question.text}
      </h3>
      <div className="clarification-inputs">
        <label>
          <span>{ru ? "Параметр / решение" : "Parameter / decision"}</span>
          <select
            value={choice}
            disabled={busy}
            onChange={(e) => setChoice(e.target.value)}
          >
            <option value="">
              {ru
                ? "Выберите вариант (необязательно)"
                : "Choose an option (optional)"}
            </option>
            {options.map((o) => (
              <option
                value={o.option_id ?? o.value}
                key={o.option_id ?? o.value}
              >
                {o.label}
              </option>
            ))}
            {allowed
              .filter((d) => !["SELECT_OPTION", "UNKNOWN", "SKIP"].includes(d))
              .map((d) => (
                <option value={d} key={d}>
                  {labels[d]}
                </option>
              ))}
          </select>
        </label>
        {kind === "shape" ? (
          <label>
            <span>
              {ru ? "Форма центрального камня" : "Center stone shape"}
            </span>
            <input
              list="center-stone-shape-suggestions"
              value={value}
              disabled={busy}
              maxLength={500}
              aria-label={ru ? "Форма камня" : "Stone shape"}
              placeholder={
                ru
                  ? "Выберите форму или напишите свою"
                  : "Choose a shape or type your own"
              }
              onChange={(e) => setValue(e.target.value)}
            />
            <datalist id="center-stone-shape-suggestions">
              {[
                ["Round", "Круглая"],
                ["Oval", "Овальная"],
                ["Princess", "Принцесса"],
                ["Emerald", "Изумрудная"],
                ["Pear", "Грушевидная"],
                ["Cushion", "Кушон"],
                ["Marquise", "Маркиз"],
                ["Heart", "Сердце"],
              ].map(([en, russian]) => (
                <option key={en} value={ru ? russian : en} />
              ))}
            </datalist>
            <div
              className="stone-shape-choices"
              role="group"
              aria-label={
                ru ? "Подсказки формы камня" : "Suggested stone shapes"
              }
            >
              {[
                ["Round", "Круглая"],
                ["Oval", "Овальная"],
                ["Princess", "Принцесса"],
                ["Emerald", "Изумрудная"],
                ["Pear", "Грушевидная"],
                ["Cushion", "Кушон"],
                ["Marquise", "Маркиз"],
                ["Heart", "Сердце"],
              ].map(([en, russian]) => {
                const suggestion = ru ? (russian ?? en ?? "") : (en ?? "");
                return (
                  <button
                    type="button"
                    key={en}
                    className={
                      value === suggestion
                        ? "shape-choice selected"
                        : "shape-choice"
                    }
                    aria-pressed={value === suggestion}
                    disabled={busy}
                    onClick={() => setValue(suggestion)}
                  >
                    {suggestion}
                  </button>
                );
              })}
            </div>
            <small className="question-help">
              {ru
                ? "Это подсказки ввода, не варианты, подтверждённые сервером. Ваш выбор обрабатывается как текст."
                : "These are typing suggestions, not server-authorized answer options. Your choice is submitted as text."}
            </small>
          </label>
        ) : kind === "dimensions" ? (
          <fieldset className="stone-dimensions">
            <legend>{ru ? "Размеры камня, мм" : "Stone dimensions, mm"}</legend>
            <div className="dimension-fields">
              {[
                {
                  key: "length",
                  label: ru ? "Длина" : "Length",
                  current: lengthMm,
                  update: setLengthMm,
                },
                {
                  key: "width",
                  label: ru ? "Ширина" : "Width",
                  current: widthMm,
                  update: setWidthMm,
                },
                {
                  key: "depth",
                  label: ru ? "Глубина" : "Depth",
                  current: depthMm,
                  update: setDepthMm,
                },
              ].map((field) => (
                <label key={field.key}>
                  <span>{field.label}</span>
                  <input
                    type="number"
                    min="0"
                    step="any"
                    inputMode="decimal"
                    value={field.current}
                    disabled={busy}
                    aria-label={field.label + " (mm)"}
                    placeholder={ru ? "Необязательно" : "Optional"}
                    onChange={(e) => field.update(e.target.value)}
                  />
                </label>
              ))}
            </div>
            <small className="question-help">
              {ru
                ? "Для сохранения размеров нужны все три известных значения. Если полного набора нет, можно пропустить вопрос или выбрать «Не знаю» — не придумывайте измерения."
                : "Saving dimensions requires all three known measurements. Otherwise skip or choose I don't know; do not invent measurements."}
            </small>
          </fieldset>
        ) : (
          <label>
            <span>
              {ru ? "Ваше значение параметра" : "Your parameter value"}
            </span>
            <input
              value={value}
              disabled={busy}
              maxLength={500}
              placeholder={
                ru
                  ? "Введите значение для вопроса выше"
                  : "Enter a value for the question above"
              }
              onChange={(e) => setValue(e.target.value)}
            />
          </label>
        )}
        <label>
          <span>
            {ru
              ? "Дополнительные пожелания / свободный текст"
              : "Additional preferences / free text"}
          </span>
          <textarea
            value={note}
            disabled={busy}
            maxLength={1400}
            aria-label={
              ru
                ? "Свободный ответ на уточнение"
                : "Clarification free-text answer"
            }
            placeholder={
              ru
                ? "Добавьте детали, которые важны для вас…"
                : "Add any details that matter to you…"
            }
            onChange={(e) => setNote(e.target.value)}
          />
        </label>
        <button
          type="button"
          disabled={busy || !canSend}
          onClick={() => {
            setValidationError("");
            if (selectedDecision === "SKIP" || selectedDecision === "UNKNOWN") {
              submit(selectedDecision, undefined, "", "");
              return;
            }
            if (
              q.question_kind === "NATIVE" &&
              selectedDecision &&
              (enteredValue.trim() || note.trim())
            ) {
              setValidationError(
                ru
                  ? "Выберите одно действие: вариант ответа или текст. Чтобы отправить текст, снимите выбранный вариант."
                  : "Choose one action: an offered answer or text. Clear the selected option to send text.",
              );
              return;
            }
            if (
              kind === "dimensions" &&
              dimensionText &&
              measurements.some(
                (v) =>
                  !v.trim() ||
                  !Number.isFinite(Number(v.replace(",", "."))) ||
                  Number(v.replace(",", ".")) <= 0,
              )
            ) {
              setValidationError(
                ru
                  ? "Укажите три положительных размера в мм или пропустите вопрос. Введённые значения сохранены на экране."
                  : "Enter three positive measurements in mm or skip this question. Your draft values are kept here.",
              );
              return;
            }
            submit(
              (selectedDecision || "") as
                "SELECT_OPTION" | "ACCEPT" | "REJECT" | "SKIP" | "UNKNOWN" | "",
              selectedOption,
              enteredValue,
              note,
            );
          }}
        >
          {ru ? "Сохранить ответ" : "Save answer"}
        </button>
        {validationError && <p role="alert">{validationError}</p>}
        {(allowed.includes("UNKNOWN") || allowed.includes("SKIP")) && (
          <div className="unknown-clarification-actions">
            {allowed.includes("UNKNOWN") && (
              <button
                type="button"
                className="quiet"
                disabled={busy}
                onClick={() => submit("UNKNOWN", undefined, "", "")}
              >
                {ru
                  ? "Не знаю — оставить неуказанным"
                  : "I don't know — leave unspecified"}
              </button>
            )}
            {allowed.includes("SKIP") && (
              <button
                type="button"
                className="quiet"
                disabled={busy}
                onClick={() => submit("SKIP", undefined, "", "")}
              >
                {ru ? "Пропустить этот вопрос" : "Skip this question"}
              </button>
            )}
          </div>
        )}
        {(allowed.includes("UNKNOWN") || allowed.includes("SKIP")) && (
          <small className="question-help">
            {ru
              ? "«Пропустить» и «Не знаю» сохраняют только выбранное решение, без черновых значений выше."
              : "Skip and I don't know save only that decision, not the draft values above."}
          </small>
        )}
        <p className="question-help">
          {ru
            ? "Отправьте одно решение или текстовый ответ. Размеры сохраняются только полным набором из трёх значений. Актуальное описание загружается с сервера."
            : "Submit one decision or text answer. Dimensions require all three measurements. JewelAI refreshes the current design from the server."}
        </p>
      </div>
    </section>
  );
}
interface Field {
  path: string;
  availability: string;
  value?: unknown;
  origin?: string;
  confirmed?: boolean;
  locked?: boolean;
}
function designFields(value: unknown, path = ""): Field[] {
  if (value === null) return [{ path, availability: "missing" }];
  if (typeof value !== "object") return [];
  const obj = value as Record<string, unknown>;
  if (typeof obj.availability === "string")
    return [
      {
        path,
        availability: obj.availability,
        value: obj.value,
        origin: typeof obj.origin === "string" ? obj.origin : "",
        confirmed: obj.confirmed === true,
        locked: obj.locked === true,
      },
    ];
  return Object.entries(obj).flatMap(([key, v]) =>
    designFields(v, path ? `${path}.${key}` : key),
  );
}
function Kb2QuestionCard({
  question,
  ru,
  busy,
  notice,
  answer,
}: {
  question: Kb2Question;
  ru: boolean;
  busy: boolean;
  notice: string;
  answer: (
    decision: "SELECT_OPTION" | "SKIP" | "UNKNOWN",
    content: string,
    option?: string,
    mixed?: boolean,
  ) => void;
}) {
  const [option, setOption] = useState("");
  const [typed, setTyped] = useState("");
  const choice = question.options.find((o) => o.id === option);
  const t = (en: string, russian: string) => (ru ? russian : en);
  return (
    <section
      className="clarification-area"
      aria-label={t("Design question", "Вопрос о дизайне")}
    >
      <p>{question.text}</p>
      {notice && <p role="alert">{notice}</p>}
      <label>
        {t("Parameter / decision", "Параметр / решение")}
        <select
          value={option}
          onChange={(event) => setOption(event.target.value)}
          disabled={busy}
        >
          <option value="">{t("Choose an option", "Выберите вариант")}</option>
          {question.options.map((item) => (
            <option key={item.id} value={item.id}>
              {item.label}
            </option>
          ))}
        </select>
      </label>
      <label>
        {t("Your parameter value", "Ваше значение параметра")}
        <input
          value={typed}
          onChange={(event) => setTyped(event.target.value)}
          disabled={busy}
        />
      </label>
      <button
        type="button"
        disabled={busy || (!typed.trim() && !choice)}
        onClick={() =>
          answer(
            "SELECT_OPTION",
            typed.trim() || choice?.label || "",
            choice?.id,
            Boolean(typed.trim() && choice),
          )
        }
      >
        {t("Save answer", "Сохранить ответ")}
      </button>
      {question.can_skip && (
        <>
          <button
            type="button"
            disabled={busy}
            onClick={() => answer("SKIP", t("Skip", "Пропустить"))}
          >
            {t("Skip", "Пропустить")}
          </button>
          <button
            type="button"
            disabled={busy}
            onClick={() => answer("UNKNOWN", t("I don't know", "Не знаю"))}
          >
            {t("I don't know", "Не знаю")}
          </button>
        </>
      )}
    </section>
  );
}

function label(path: string) {
  return path.replaceAll("_", " ").replaceAll(".", " / ");
}
function display(value: unknown): string {
  if (Array.isArray(value)) return value.map(display).join(", ");
  if (typeof value === "object" && value !== null) {
    const obj = value as Record<string, unknown>;
    if (typeof obj.value === "number" && typeof obj.unit === "string")
      return `${obj.value} ${obj.unit}`;
    return Object.entries(obj)
      .map(([key, v]) => `${label(key)}: ${display(v)}`)
      .join("; ");
  }
  return typeof value === "string" || typeof value === "number"
    ? String(value).replaceAll("_", " ")
    : JSON.stringify(value);
}

function friendlyFinalStatus(reason: string, ru: boolean): string {
  if (!reason || reason === "final_output_blocked")
    return ru
      ? "Для итогового промпта нужны ещё некоторые решения. Ответьте на вопросы слева или продолжите описание."
      : "A few design details still need your input. Answer a question or continue describing your jewelry.";
  return ru
    ? "Не удалось загрузить итоговый результат. Ваша беседа сохранена, попробуйте обновить страницу."
    : "The final result could not be loaded. Your conversation is saved; try refreshing.";
}

function humanReadiness(readiness: string, ru: boolean): string {
  if (readiness === "READY" || readiness === "READY_WITH_UNRESOLVED")
    return ru
      ? "Промпт сформирован. Можно скопировать результат."
      : "Your prompt is available. Copy it when you're ready.";
  return ru ? "Продолжите уточнять дизайн" : "Continue refining your design";
}
