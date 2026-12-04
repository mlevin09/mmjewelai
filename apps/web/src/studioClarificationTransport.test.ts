import { describe, expect, it, vi } from "vitest";
import type { EnrichmentClient } from "./enrichment";
import { studioClarificationTransport } from "./studioClarificationTransport";

describe("ST-02 versioned API transport", () => {
  it("admits the retained first Submit once and recovers a pending response without new input", async () => {
    const preview = {
      schema_version: "1.0.0",
      revision_id: "before",
      saved_details: [],
      admission_status: "required",
      delivery_status: "none",
    };
    const pending = {
      ...preview,
      admission_status: "admitted",
      delivery_status: "pending",
      request_id: "first-turn-id",
    };
    const delivered = {
      ...pending,
      delivery_status: "delivered",
      reply: { text: "Ready to continue.", origin: "model" },
    };
    const request = vi
      .fn<(path: string, options: RequestInit) => Promise<unknown>>()
      .mockResolvedValueOnce(preview)
      .mockResolvedValueOnce(pending)
      .mockResolvedValueOnce(delivered);
    const transport = studioClarificationTransport(
      {
        path: "/v1/sessions/pilot/prompt-enrichment",
        organizationId: "org",
        api: { request },
      } as unknown as EnrichmentClient,
      "first-turn-id",
    );
    expect(
      (await transport.read(new AbortController().signal)).pendingDeliveryId,
    ).toBe("first-turn-id");
    expect((await transport.retryDelivery?.("first-turn-id"))?.reply).toBe(
      "Ready to continue.",
    );
    const body = (i: number) => {
      const payload = request.mock.calls[i]?.[1].body;
      return typeof payload === "string"
        ? (JSON.parse(payload) as unknown)
        : undefined;
    };
    expect(body(0)).toBeUndefined();
    expect(body(1)).toEqual({
      schema_version: "1.0.0",
      action: "admit",
      request_id: "first-turn-id",
      expected_revision_id: "before",
    });
    expect(body(2)).toEqual({
      schema_version: "1.0.0",
      action: "retry_delivery",
      request_id: "first-turn-id",
    });
  });
  it.each([
    ["en", "18 karat"],
    ["ru", "18 карат"],
  ])(
    "formats a canonical typed purity after read and reload (%s)",
    async (locale, label) => {
      const response = {
        schema_version: "1.0.0",
        revision_id: "saved",
        locale,
        saved_details: [
          {
            target: "metal.purity",
            label: "Purity",
            value: { value: 18, unit: "karat" },
          },
        ],
      };
      const client = {
        path: "/v1/sessions/pilot/prompt-enrichment",
        organizationId: "org",
        api: { request: vi.fn().mockResolvedValue(response) },
      } as unknown as EnrichmentClient;
      for (let load = 0; load < 2; load++) {
        const view = await studioClarificationTransport(client).read(
          new AbortController().signal,
        );
        expect(view.saved).toEqual([
          { field: "metal.purity", label: "Purity", value: label },
        ]);
      }
      expect(response.saved_details[0]?.value).toEqual({
        value: 18,
        unit: "karat",
      });
    },
  );
});
