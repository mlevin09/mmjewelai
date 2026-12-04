import { useEffect, useRef, useState } from "react";

export interface ClarificationView {
  revision: string;
  saved: ReadonlyArray<{
    field: string;
    label: string;
    value: string;
    groupId?: string;
  }>;
  question?: {
    id: string;
    text: string;
    options: ReadonlyArray<{ id: string; label: string }>;
    canSkip: boolean;
  };
  reply?: string;
  replyOrigin?: string;
  outcome?: "APPLIED" | "CLARIFY" | "SKIPPED" | "UNKNOWN" | "NO_CHANGE";
  pendingDeliveryId?: string;
}

export type ClarificationExitBlock = "draft" | "pending" | null;

export interface ClarificationInput {
  revision: string;
  questionId?: string;
  action: "send" | "skip";
  text: string;
  optionId?: string;
}

/** Renders the current conversation turn; the authoritative view comes from Studio's backend. */
export function StudioClarificationRound({
  view,
  locale,
  onSubmit,
  onRetryDelivery,
  onExitBlockChange,
}: {
  view: ClarificationView;
  locale: "en" | "ru";
  onSubmit: (input: ClarificationInput) => Promise<boolean | void>;
  onRetryDelivery?: (requestId: string) => Promise<boolean | void>;
  onExitBlockChange?: (block: ClarificationExitBlock) => void;
}) {
  const [text, setText] = useState("");
  const [draftOption, setDraftOption] = useState<{
    questionId: string;
    id: string;
  }>();
  const [pending, setPending] = useState(false);
  const [error, setError] = useState(false);
  const flight = useRef(false);
  const t = (en: string, ru: string) => (locale === "ru" ? ru : en);
  const question = view.question;
  // The retained question supplies the controls and ID. After a conflict the
  // response supplies the single prompt for those same controls.
  const conflictPrompt =
    view.outcome === "CLARIFY" && question ? view.reply?.trim() : undefined;
  const replyPrefix =
    view.replyOrigin === "fallback"
      ? t("Automatic response: ", "Автоматический ответ: ")
      : "";
  const nongrouped = view.saved.filter((detail) => !detail.groupId);
  const groups = new Map<string, (typeof view.saved)[number][]>();
  for (const detail of view.saved) {
    if (!detail.groupId) continue;
    const rows = groups.get(detail.groupId) ?? [];
    rows.push(detail);
    groups.set(detail.groupId, rows);
  }
  const detailList = (rows: typeof view.saved) => (
    <dl>
      {rows.map(({ field, label, value }) => (
        <div key={field}>
          <dt>{label}</dt>
          <dd>{value}</dd>
        </div>
      ))}
    </dl>
  );
  const cannotSend = pending || !!view.pendingDeliveryId;
  const optionId =
    draftOption?.questionId === question?.id &&
    question?.options.some(({ id }) => id === draftOption?.id)
      ? draftOption?.id
      : undefined;

  const exitBlock = cannotSend
    ? "pending"
    : text.trim() || optionId
      ? "draft"
      : null;
  useEffect(() => {
    onExitBlockChange?.(exitBlock);
  }, [exitBlock, onExitBlockChange]);

  async function send(action: ClarificationInput["action"]) {
    if (flight.current || view.pendingDeliveryId) return;
    if (action === "skip" && !question?.canSkip) return;
    if (action === "send" && !text.trim() && !optionId) return;
    flight.current = true;
    setPending(true);
    setError(false);
    try {
      const delivered = await onSubmit({
        revision: view.revision,
        questionId: question?.id,
        action,
        text: action === "send" ? text : "",
        optionId: action === "send" ? optionId : undefined,
      });
      if (delivered !== false) {
        if (action === "send") setText("");
        setDraftOption(undefined);
      }
    } catch {
      setError(true);
    } finally {
      flight.current = false;
      setPending(false);
    }
  }

  async function retryDelivery() {
    if (flight.current || !view.pendingDeliveryId || !onRetryDelivery) return;
    flight.current = true;
    setPending(true);
    setError(false);
    try {
      if ((await onRetryDelivery(view.pendingDeliveryId)) !== false) {
        setText("");
        setDraftOption(undefined);
      }
    } catch {
      setError(true);
    } finally {
      flight.current = false;
      setPending(false);
    }
  }

  return (
    <section aria-busy={pending}>
      <h2>{t("Saved details", "Сохранённые параметры")}</h2>
      {nongrouped.length > 0 && detailList(nongrouped)}
      {Array.from(groups, ([groupId, rows], index) => (
        <section
          key={groupId}
          aria-label={t(
            `Stone group ${index + 1}`,
            `Группа камней ${index + 1}`,
          )}
        >
          <h3>{t(`Stone group ${index + 1}`, `Группа камней ${index + 1}`)}</h3>
          {detailList(rows)}
        </section>
      ))}
      {view.reply &&
        !conflictPrompt &&
        view.reply.trim() !== question?.text.trim() && (
          <p role="status">
            {replyPrefix}
            {view.reply}
          </p>
        )}
      {view.pendingDeliveryId && (
        <p role="status">
          {t(
            "Your turn is recorded. The reply is pending.",
            "Ход записан. Ответ ещё не доставлен.",
          )}{" "}
          {onRetryDelivery && (
            <button
              type="button"
              disabled={pending}
              onClick={() => void retryDelivery()}
            >
              {t("Retry reply", "Повторить доставку ответа")}
            </button>
          )}
        </p>
      )}
      {error && (
        <p role="alert">
          {t(
            "Could not verify the result. Your draft is still here.",
            "Не удалось проверить результат. Черновик сохранён.",
          )}
        </p>
      )}
      <form
        onSubmit={(event) => {
          event.preventDefault();
          void send("send");
        }}
      >
        {question && (
          <fieldset disabled={cannotSend}>
            <legend>
              {conflictPrompt ? (
                <span role="status">
                  {replyPrefix}
                  {conflictPrompt}
                </span>
              ) : (
                question.text
              )}
            </legend>
            {question.options.length > 0 && (
              <label>
                {t("Optional choices", "Варианты ответа")}
                <select
                  value={optionId ?? ""}
                  onChange={(event) => {
                    const id = event.currentTarget.value;
                    setDraftOption(
                      id ? { questionId: question.id, id } : undefined,
                    );
                  }}
                >
                  <option value="">
                    {t("Choose an option", "Выберите вариант")}
                  </option>
                  {question.options.map(({ id, label }) => (
                    <option key={id} value={id}>
                      {label}
                    </option>
                  ))}
                </select>
              </label>
            )}
            {question.canSkip && (
              <button type="button" onClick={() => void send("skip")}>
                {t("Skip", "Пропустить")}
              </button>
            )}
          </fieldset>
        )}
        <div
          className="studio-round-composer"
          role="group"
          aria-label={t("Message composer", "Ввод сообщения")}
        >
          <label>
            {t("Message", "Сообщение")}
            <textarea
              disabled={cannotSend}
              maxLength={2000}
              value={text}
              onChange={(event) => setText(event.currentTarget.value)}
            />
          </label>
          <button
            type="submit"
            disabled={cannotSend || (!text.trim() && !optionId)}
          >
            {t("Send", "Отправить")}
          </button>
        </div>
      </form>
    </section>
  );
}
