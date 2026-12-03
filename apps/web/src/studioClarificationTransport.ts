import type { EnrichmentClient } from "./enrichment";
import type { StudioClarificationTransport } from "./StudioClarificationController";
import type { ClarificationView } from "./StudioClarificationRound";

interface WireView {
  schema_version: "1.0.0";
  revision_id: string;
  saved_details: {
    target: string;
    label: string;
    value: string;
    display_value?: string | null;
  }[];
  question?: {
    id: string;
    text: string;
    options: { id: string; label: string }[];
    can_skip: boolean;
  } | null;
  reply?: { text: string; origin: string } | null;
  delivery_status?: string;
  request_id?: string | null;
  admission_status?: "required" | "admitted";
}

export function studioClarificationTransport(
  client: EnrichmentClient,
  initialTurnId?: string,
): StudioClarificationTransport {
  const url = `${client.path}/clarification-round`;
  const project = (wire: WireView): ClarificationView => {
    if (wire.schema_version !== "1.0.0") {
      throw new Error("Unexpected clarification contract");
    }
    return {
      revision: wire.revision_id,
      saved: wire.saved_details.map(
        ({ target, label, value, display_value }) => ({
          field: target,
          label,
          value: display_value ?? value,
        }),
      ),
      question: wire.question
        ? {
            id: wire.question.id,
            text: wire.question.text,
            options: wire.question.options,
            canSkip: wire.question.can_skip,
          }
        : undefined,
      reply: wire.reply?.text,
      replyOrigin: wire.reply?.origin,
      pendingDeliveryId:
        wire.delivery_status === "pending"
          ? (wire.request_id ?? undefined)
          : undefined,
    };
  };
  return {
    async read(signal) {
      const preview = await client.api.request<WireView>(url, {
        organizationId: client.organizationId,
        cache: "no-store",
        signal,
      });
      if (
        preview.schema_version !== "1.0.0" ||
        preview.admission_status !== "required"
      )
        return project(preview);
      if (!initialTurnId)
        throw new Error("Missing retained first-turn identity");
      return project(
        await client.api.request<WireView>(url, {
          organizationId: client.organizationId,
          cache: "no-store",
          method: "POST",
          signal,
          body: JSON.stringify({
            schema_version: "1.0.0",
            action: "admit",
            request_id: initialTurnId,
            expected_revision_id: preview.revision_id,
          }),
        }),
      );
    },
    async retryDelivery(requestId) {
      return project(
        await client.api.request<WireView>(url, {
          organizationId: client.organizationId,
          cache: "no-store",
          method: "POST",
          body: JSON.stringify({
            schema_version: "1.0.0",
            request_id: requestId,
            action: "retry_delivery",
          }),
        }),
      );
    },
    async send(input, requestId) {
      return project(
        await client.api.request<WireView>(url, {
          organizationId: client.organizationId,
          cache: "no-store",
          method: "POST",
          body: JSON.stringify({
            schema_version: "1.0.0",
            request_id: requestId,
            expected_revision_id: input.revision,
            question_id: input.questionId ?? null,
            action: input.action,
            text: input.text,
            option_id: input.optionId ?? null,
          }),
        }),
      );
    },
  };
}
