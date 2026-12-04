import { useCallback, useEffect, useRef, useState } from "react";
import { ApiError } from "./api";
import {
  StudioClarificationRound,
  type ClarificationExitBlock,
  type ClarificationInput,
  type ClarificationView,
} from "./StudioClarificationRound";

export interface StudioClarificationTransport {
  read(signal: AbortSignal): Promise<ClarificationView>;
  retryDelivery?(requestId: string): Promise<ClarificationView>;
  send(
    input: ClarificationInput,
    requestId: string,
  ): Promise<ClarificationView>;
}

/** Connect the server-owned round to the renderer without inventing choices or writes. */
export function StudioClarificationController({
  transport,
  locale,
  onExitBlockChange,
}: {
  transport: StudioClarificationTransport;
  locale: "en" | "ru";
  onExitBlockChange?: (block: ClarificationExitBlock) => void;
}) {
  const [view, setView] = useState<ClarificationView | null>(null);
  const [status, setStatus] = useState<
    "loading" | "ready" | "unavailable" | "error"
  >("loading");
  const [needsReload, setNeedsReload] = useState(false);
  const retry = useRef<{ command: string; requestId: string } | undefined>(
    undefined,
  );
  const generation = useRef(0);
  const read = useRef<AbortController | undefined>(undefined);
  const t = (en: string, ru: string) => (locale === "ru" ? ru : en);

  const load = useCallback(async () => {
    const current = ++generation.current;
    read.current?.abort();
    const controller = new AbortController();
    read.current = controller;
    setStatus("loading");
    try {
      const verified = await transport.read(controller.signal);
      if (current !== generation.current) return;
      setView(verified);
      setNeedsReload(false);
      setStatus("ready");
    } catch (e) {
      if (current !== generation.current || controller.signal.aborted) return;
      setStatus(
        e instanceof ApiError && e.status === 404 ? "unavailable" : "error",
      );
    }
  }, [transport]);

  useEffect(() => {
    void load();
    return () => {
      generation.current += 1;
      read.current?.abort();
      retry.current = undefined;
    };
  }, [load]);

  async function submit(input: ClarificationInput) {
    if (needsReload) throw new Error("Reload required");
    const command = JSON.stringify(input);
    if (retry.current?.command !== command)
      retry.current = { command, requestId: crypto.randomUUID() };
    const current = generation.current;
    try {
      const verified = await transport.send(input, retry.current.requestId);
      if (current !== generation.current) return false;
      setView(verified);
      retry.current = undefined;
      return !verified.pendingDeliveryId;
    } catch (e) {
      if (
        current === generation.current &&
        e instanceof ApiError &&
        e.status === 409
      )
        setNeedsReload(true);
      throw e;
    }
  }

  if (status === "unavailable" && !view) return null;
  return (
    <>
      {status === "loading" && (
        <p role="status">
          {t("Loading the conversation…", "Загружаем диалог…")}
        </p>
      )}
      {(status === "error" || needsReload) && (
        <p>
          {t(
            "Could not verify the current conversation.",
            "Не удалось проверить текущий диалог.",
          )}{" "}
          <button type="button" onClick={() => void load()}>
            {t("Restore saved data", "Восстановить сохранённые данные")}
          </button>
        </p>
      )}
      {view && (
        <StudioClarificationRound
          view={view}
          locale={locale}
          onSubmit={submit}
          onExitBlockChange={onExitBlockChange}
          onRetryDelivery={
            transport.retryDelivery
              ? async (id) => {
                  const current = generation.current;
                  const verified = await transport.retryDelivery?.(id);
                  if (current !== generation.current || !verified) return false;
                  setView(verified);
                  return !verified.pendingDeliveryId;
                }
              : undefined
          }
        />
      )}
    </>
  );
}
