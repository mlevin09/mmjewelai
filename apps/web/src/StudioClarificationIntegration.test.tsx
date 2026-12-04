import {
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
  within,
} from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { afterEach, describe, expect, it, vi } from "vitest";
import { NaturalTurnPilot } from "./NaturalTurnPilot";
import type {
  Conversation,
  EnrichmentClient,
  NaturalTurnRead,
} from "./enrichment";
import type { Session } from "./types";

afterEach(() => {
  cleanup();
  vi.unstubAllEnvs();
});

describe("ST-02 in the existing Studio conversation", () => {
  it("shows a server-chosen question after a saved first turn, sends once, then keeps the composer", async () => {
    vi.stubEnv("VITE_ST02_CLARIFICATION_ENABLED", "true");
    const saved: NaturalTurnRead = {
      schema_version: "2.0.0",
      commit_status: "committed",
      delivery_status: "delivered",
      evidence: {
        message_id: "message",
        request: {
          turn_id: "turn",
          expected_revision_id: "start",
          original_text: "A piece in white gold, please.",
        },
      },
      input_hash: "hash",
      delivered_reply: { origin: "model", text: "White gold is saved." },
      current_revision: { revision_id: "r1" },
      current_brief: "White gold",
      is_current_revision: true,
    };
    const before = {
      schema_version: "1.0.0",
      revision_id: "r1",
      saved_details: [
        { target: "metal.material", label: "Metal", value: "Gold" },
        {
          target: "metal.purity",
          label: "Purity",
          value: { value: 18, unit: "karat" },
        },
        ...[
          ["source_sapphire", "sapphire", "oval"],
          ["source_round", "diamond", "round"],
          ["source_pear", "diamond", "pear"],
        ].flatMap(([id, material, shape]) =>
          ["material", "shape"].map((field) => {
            const target = `stone_groups.${id}.stones.${field}`;
            return {
              target,
              label: target,
              value: field === "shape" ? shape : material,
            };
          }),
        ),
      ],
      question: {
        id: "q1",
        text: "How should it attach?",
        options: [{ id: "option-a", label: "Option from server" }],
        can_skip: true,
      },
      reply: null,
    };
    const after = {
      ...before,
      revision_id: "r2",
      saved_details: [
        ...before.saved_details,
        {
          target: "some.registered.field",
          label: "Attachment",
          value: "option_from_server",
          display_value: "Localized attachment value",
        },
      ],
      question: null,
      reply: { origin: "model", text: "Your attachment is saved." },
    };
    let finishSend!: (view: typeof after) => void;
    const inFlight = new Promise<typeof after>((resolve) => {
      finishSend = resolve;
    });
    const request = vi
      .fn<(path: string, options: RequestInit) => Promise<unknown>>()
      .mockResolvedValueOnce(before)
      .mockReturnValueOnce(inFlight);
    const client = {
      path: "/v1/sessions/session/prompt-enrichment",
      organizationId: "org",
      sessionId: "session",
      api: { request },
    } as unknown as EnrichmentClient;
    const onViewCurrent = vi.fn().mockResolvedValue(undefined);
    render(
      <MemoryRouter>
        <NaturalTurnPilot
          client={client}
          session={{ locale: "en", project_id: "project" } as Session}
          snapshot={{ revision: { revision_id: "r1" } } as Conversation}
          saved={saved}
          options={{
            schema_version: "2.0.0",
            model_configured: true,
            locale: "en",
            options: [],
          }}
          onClose={vi.fn()}
          onViewCurrent={onViewCurrent}
        />
      </MemoryRouter>,
    );
    expect(
      await screen.findByText("A piece in white gold, please."),
    ).toBeInTheDocument();
    expect(await screen.findByText("18 karat")).toBeInTheDocument();
    const groups = screen.getAllByRole("region", { name: /^Stone group / });
    expect(groups).toHaveLength(3);
    expect(within(groups[0]!).getByText("oval")).toBeInTheDocument();
    expect(within(groups[1]!).getByText("round")).toBeInTheDocument();
    expect(within(groups[2]!).getByText("pear")).toBeInTheDocument();
    expect(screen.queryByText(/source_sapphire/)).not.toBeInTheDocument();
    const list = await screen.findByRole("combobox");
    const composer = screen.getByRole("textbox");
    const viewDesign = screen.getByRole("button", {
      name: "View saved design",
    });
    const send = screen.getByRole("button", { name: /^Send$/ });
    expect(viewDesign).toBeEnabled();
    fireEvent.change(composer, { target: { value: "An unsent draft" } });
    expect(viewDesign).toBeDisabled();
    fireEvent.click(viewDesign);
    expect(composer).toHaveValue("An unsent draft");
    fireEvent.change(composer, { target: { value: "" } });
    expect(viewDesign).toBeEnabled();
    expect(list).toHaveValue("");
    fireEvent.change(list, { target: { value: "option-a" } });
    expect(request).toHaveBeenCalledTimes(1);
    expect(viewDesign).toBeDisabled();
    fireEvent.click(viewDesign);
    expect(onViewCurrent).not.toHaveBeenCalled();
    fireEvent.click(send);
    expect(viewDesign).toBeDisabled();
    expect(composer).toBeDisabled();
    finishSend(after);
    expect(
      await screen.findByText("Your attachment is saved."),
    ).toBeInTheDocument();
    expect(screen.getByText("Localized attachment value")).toBeInTheDocument();
    expect(request).toHaveBeenCalledTimes(2);
    const sent = request.mock.calls[1];
    if (!sent) throw new Error("Expected a second request");
    expect(sent[0]).toBe(
      "/v1/sessions/session/prompt-enrichment/clarification-round",
    );
    const body = sent[1].body;
    if (typeof body !== "string")
      throw new Error("Expected a JSON request body");
    const payload = JSON.parse(body) as Record<string, unknown>;
    expect(typeof payload.request_id).toBe("string");
    expect(payload).toMatchObject({
      schema_version: "1.0.0",
      expected_revision_id: "r1",
      question_id: "q1",
      action: "send",
      text: "",
      option_id: "option-a",
    });
    expect(screen.getByRole("textbox")).toBe(composer);
    expect(screen.queryByRole("combobox")).not.toBeInTheDocument();
    expect(screen.getByText("18 karat")).toBeInTheDocument();
    expect(
      screen.queryByRole("button", { name: "Continue with my design" }),
    ).not.toBeInTheDocument();
    await waitFor(() => expect(viewDesign).toBeEnabled());
    expect(viewDesign.closest("form")).toBeNull();
    expect(
      screen.getByRole("region", { name: "Verified first turn" }),
    ).toContainElement(viewDesign);
    fireEvent.click(viewDesign);
    await waitFor(() => expect(onViewCurrent).toHaveBeenCalledOnce());
    expect(request).toHaveBeenCalledTimes(2);
  });
});
