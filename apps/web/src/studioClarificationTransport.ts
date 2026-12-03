import type { EnrichmentClient } from "./enrichment";
import type { StudioClarificationTransport } from "./StudioClarificationController";
import type { ClarificationView } from "./StudioClarificationRound";

interface WireView {
  schema_version: "1.0.0";
  revision_id: string;
  locale?: "en" | "ru";
  saved_details: {
    target: string;
    label: string;
    value: unknown;
    display_value?: string | null;
  }[];
  question?: {
    id: string;
    text: string;
    options: { id: string; label: string }[];
    can_skip: boolean;
  } | null;
  reply?: { text: string; origin: string } | null;
  outcome?: ClarificationView["outcome"] | null;
  delivery_status?: string;
  request_id?: string | null;
  admission_status?: "required" | "admitted";
}

const measurementUnits = new Map([
  ["mm", ["mm", "мм"]],
  ["cm", ["cm", "см"]],
  ["ct", ["ct", "карат"]],
  ["karat", ["karat", "карат"]],
  ["percent", ["%", "%"]],
  ["g", ["g", "г"]],
]);

function savedValueText(value: unknown, locale: "en" | "ru"): string {
  const ru = locale === "ru";
  const number = new Intl.NumberFormat(locale, {
    maximumSignificantDigits: 15,
  });
  if (typeof value === "string") return value;
  if (typeof value === "number" && Number.isFinite(value))
    return number.format(value);
  if (typeof value === "boolean")
    return value ? (ru ? "Да" : "Yes") : ru ? "Нет" : "No";
  if (
    value &&
    typeof value === "object" &&
    "value" in value &&
    typeof value.value === "number" &&
    Number.isFinite(value.value) &&
    "unit" in value &&
    typeof value.unit === "string"
  ) {
    const unit = measurementUnits.get(value.unit)?.[ru ? 1 : 0];
    if (unit)
      return number.format(value.value) + (unit === "%" ? "" : " ") + unit;
  }
  return ru ? "Нет отображаемого значения" : "Display unavailable";
}

const stoneFieldLabels = new Map([
  ["material", ["Material", "Материал"]],
  ["shape", ["Shape", "Форма"]],
  ["cut", ["Cut", "Огранка"]],
  ["color", ["Color", "Цвет"]],
  ["quantity", ["Quantity", "Количество"]],
  ["dimensions", ["Dimensions", "Размеры"]],
  ["weight", ["Weight", "Вес"]],
  ["setting", ["Setting", "Закрепка"]],
]);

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
        ({ target, label, value, display_value }) => {
          const locale = wire.locale ?? "en";
          const group = /^stone_groups\.([^.]+)\.(?:stones\.)?([^.]+)$/.exec(
            target,
          );
          const leaf = group?.[2];
          const fieldLabel =
            leaf && label === target
              ? (stoneFieldLabels.get(leaf)?.[locale === "ru" ? 1 : 0] ??
                leaf.replace(/_/g, " "))
              : label;
          return {
            field: target,
            label: fieldLabel,
            value: display_value ?? savedValueText(value, locale),
            ...(group?.[1] ? { groupId: group[1] } : {}),
          };
        },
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
      outcome: wire.outcome ?? undefined,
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
