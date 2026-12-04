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
import { http, HttpResponse } from "msw";
import { ApiClient } from "./api";
import { EnrichmentWorkspace } from "./EnrichmentWorkspace";
import { server } from "./test/server";

afterEach(() => {
  cleanup();
  sessionStorage.clear();
});
const root = "http://localhost:8000";
const prefix = `${root}/v1/sessions/session/prompt-enrichment`;
function setup(locale = "en", questions = "2.0.0", rules = "2.0.0") {
  let original = "";
  let saved = false;
  let historical = false;
  let forbidden = false;
  let failedRead: "receipt" | "conversation" | null = null;
  const commands: unknown[] = [];
  const reply =
    locale === "ru"
      ? "Принято: серьги. Остальные слова сохранены, но не приняты как параметры."
      : "Accepted: earrings. Remaining words retained, not accepted as parameters.";
  const receipt = () => ({
    schema_version: "1.0.0",
    receipt: {
      schema_version: "1.0.0",
      binding: { message_id: "m1", result_revision_id: "r2" },
      reply_origin: "deterministic_fallback",
      reply_text: reply,
    },
    is_current_revision: !historical,
    current_revision_id: historical ? "r3" : "r2",
  });
  server.use(
    http.get(`${root}/sessions/session`, () =>
      HttpResponse.json({
        session_id: "session",
        project_id: "project",
        role_id: "retail_client",
        locale,
        artifacts: { questions, rules },
      }),
    ),
    http.get(`${prefix}/conversation`, () => {
      if (saved && failedRead === "conversation")
        return HttpResponse.json({ error: "read_failure" }, { status: 503 });
      return HttpResponse.json({
        schema_version: "1.0.0",
        session_id: "session",
        state: historical
          ? {
              schema_version: "3.0.0",
              retained_base: "F",
              extension_profile: null,
              continuation_enabled: false,
              current_frame: { revision_id: "r3" },
              questions: [],
              status: "clarification_required",
              description: { text: "Current platinum earrings." },
              protection_projection: { roots: [], pending_requests: [] },
              native_frontier: null,
            }
          : null,
        revision: {
          revision_id: historical ? "r3" : saved ? "r2" : "r1",
          design: historical
            ? {
                metal: {
                  material: {
                    availability: "value",
                    value: "platinum",
                    origin: "explicit",
                    confirmed: false,
                    locked: false,
                  },
                },
              }
            : {},
        },
        events: saved
          ? [
              {
                event_id: "e1",
                kind: "user",
                message_id: "m1",
                text: original,
              },
              ...(historical
                ? [
                    {
                      event_id: "e2",
                      kind: "user",
                      message_id: "m2",
                      text: "Use platinum for the metal material.",
                    },
                  ]
                : []),
            ]
          : [],
      });
    }),
    http.get(`${prefix}/first-turn`, () =>
      forbidden
        ? HttpResponse.json(
            { error: "forbidden", detail: "Denied" },
            { status: 403 },
          )
        : saved && failedRead === "receipt"
          ? HttpResponse.json({ error: "read_failure" }, { status: 503 })
          : saved
            ? HttpResponse.json(receipt())
            : HttpResponse.json(
                { error: "not_found", detail: "No receipt" },
                { status: 404 },
              ),
    ),
    http.get(`${prefix}/first-turn/options`, () =>
      HttpResponse.json({ error: "not_found" }, { status: 404 }),
    ),
    http.post(`${prefix}/first-turn/messages`, async ({ request }) => {
      expect(request.headers.get("X-Organization-ID")).toBe("org");
      const body = (await request.json()) as { content: string };
      original = body.content;
      commands.push(body);
      return HttpResponse.json({ message_id: "m1" });
    }),
    http.post(`${root}/sessions/session/messages`, () => {
      throw new Error(
        "Pilot must not call the legacy trimming Message endpoint",
      );
    }),
    http.post(`${prefix}/first-turn`, async ({ request }) => {
      expect(request.headers.get("X-Organization-ID")).toBe("org");
      commands.push(await request.json());
      saved = true;
      return HttpResponse.json(receipt(), { status: 201 });
    }),
    http.post(`${prefix}/initial`, () => {
      throw new Error("Pilot must not call legacy initial");
    }),
    http.get(`${prefix}/completions/current`, () =>
      HttpResponse.json({ error: "not_found" }, { status: 404 }),
    ),
  );
  const api = new ApiClient(root, async () => "test-token", vi.fn());
  const mount = (principal = "test-principal") =>
    render(
      <MemoryRouter>
        <EnrichmentWorkspace
          api={api}
          principalScope={principal}
          organizationId="org"
          sessionId="session"
        />
      </MemoryRouter>,
    );
  return {
    mount,
    commands,
    reply,
    historical: () => {
      historical = true;
    },
    deny: () => {
      forbidden = true;
    },
    failRead: (kind: typeof failedRead) => {
      failedRead = kind;
    },
  };
}
describe("Studio KB2 reviewer regressions", () => {
  it("retries the exact command after reload and copies the current final prompt", async () => {
    const f = setup();
    const first = "White gold earrings with a sapphire.";
    const corrected = "Platinum earrings with a sapphire.";
    const input = "Replace gold with platinum.";
    const frame = {
      source_contract: "jewelai.kb2.native/1.0.0",
      first_turn_hash: "first-turn-hash",
      round_hashes: ["clarification-hash"],
      revision_id: "r2",
      revision_sha256: "r2-hash",
      native_cycle_id: null,
      sequence: 0,
      history_root_sha256: "history-r2",
    } as const;
    const posts: unknown[] = [];
    let legacyPosts = 0;
    const messages = new Set<string>();
    let saved = false;
    let completed = false;
    const currentFrame = () =>
      !saved
        ? frame
        : {
            ...frame,
            revision_id: "r3",
            revision_sha256: "r3-hash",
            native_cycle_id: completed ? "cycle-2" : "cycle-1",
            sequence: completed ? 2 : 1,
            history_root_sha256: completed ? "history-finished" : "history-r3",
          };
    server.use(
      http.get(`${prefix}/first-turn`, () =>
        HttpResponse.json({
          schema_version: "2.0.0",
          commit_status: "committed",
          delivery_status: "delivered",
          evidence: {
            request: {
              turn_id: "first",
              expected_revision_id: "r1",
              original_text: first,
            },
          },
          input_hash: frame.first_turn_hash,
          delivered_reply: { origin: "model", text: first },
          current_revision: { revision_id: saved ? "r3" : "r2" },
          current_brief: first,
          is_current_revision: !saved,
        }),
      ),
      http.get(`${prefix}/first-turn/options`, () =>
        HttpResponse.json({
          schema_version: "2.0.0",
          locale: "en",
          model_configured: true,
          options: [],
        }),
      ),
      http.get(`${prefix}/conversation`, () => {
        const revision = { revision_id: saved ? "r3" : "r2", design: {} };
        return HttpResponse.json({
          schema_version: "1.0.0",
          session_id: "session",
          revision,
          events: [],
          state: {
            schema_version: "4.0.0",
            contract_profile: frame.source_contract,
            current_frame: currentFrame(),
            description: saved ? corrected : first,
            capabilities: { correct: true, complete: true },
          },
        });
      }),
      http.post(`${root}/sessions/session/messages`, () => {
        legacyPosts++;
        return HttpResponse.json(
          { error: "unexpected generic message" },
          { status: 500 },
        );
      }),
      http.get(`${prefix}/completions/current`, () =>
        HttpResponse.json({
          schema_version: "4.0.0",
          current_frame: currentFrame(),
          status: completed ? "FINAL" : "EDITING",
          final_output: completed
            ? {
                readiness: "READY",
                prompt_text: corrected,
                source_frame: currentFrame(),
              }
            : null,
        }),
      ),
      http.post(`${prefix}/completions`, async ({ request }) => {
        expect(await request.json()).toMatchObject({
          schema_version: "4.0.0",
          source_mode: "inline-content/1.0.0",
          content: "NO",
          anything_else: "NO",
          expected_head: currentFrame(),
        });
        completed = true;
        return HttpResponse.json({ schema_version: "4.0.0", outcome: "FINAL" });
      }),
      http.post(`${prefix}/corrections`, async ({ request }) => {
        const body = (await request.json()) as { message_id: string };
        posts.push(body);
        messages.add(body.message_id);
        saved = true;
        if (posts.length === 1) return HttpResponse.error();
        return HttpResponse.json({
          schema_version: "4.0.0",
          outcome: "APPLIED",
        });
      }),
    );
    const page = f.mount();
    fireEvent.click(
      await screen.findByRole("button", { name: "View saved design" }),
    );
    const field = await screen.findByRole("textbox", { name: "Your message" });
    const submit = () => screen.getByRole("button", { name: "Update design" });
    fireEvent.change(field, { target: { value: input } });
    fireEvent.click(submit());
    await screen.findByRole("alert");
    expect(field).toHaveValue(input);
    page.unmount();
    const differentUser = f.mount("another-principal");
    await screen.findByRole("textbox", { name: "Your message" });
    expect(
      screen.queryByRole("button", { name: "Retry last action" }),
    ).not.toBeInTheDocument();
    expect(posts).toHaveLength(1);
    differentUser.unmount();
    const restored = f.mount();
    const restoredField = await screen.findByRole("textbox", {
      name: "Your message",
    });
    fireEvent.change(restoredField, {
      target: { value: "Do not send this different action yet." },
    });
    fireEvent.click(submit());
    expect(await screen.findByRole("alert")).toHaveTextContent(
      "Retry the previous action",
    );
    expect(posts).toHaveLength(1);
    const retry = await screen.findByRole("button", {
      name: "Retry last action",
    });
    await waitFor(() => expect(retry).toBeEnabled());
    fireEvent.click(retry);
    await waitFor(() => expect(posts).toHaveLength(2));
    expect(posts[1]).toEqual(posts[0]);
    let design = await screen.findByRole("region", {
      name: "Current design text",
    });
    expect(await within(design).findByText(corrected)).toBeInTheDocument();
    expect(messages.size).toBe(1);
    expect(legacyPosts).toBe(0);
    expect(posts).toHaveLength(2);
    expect(posts[0]).toEqual(posts[1]);
    expect(posts[0]).toMatchObject({
      schema_version: "4.0.0",
      source_mode: "inline-content/1.0.0",
      content: input,
      expected_head: frame,
    });
    await waitFor(() =>
      expect(
        screen.queryByRole("button", { name: "Retry last action" }),
      ).not.toBeInTheDocument(),
    );
    restored.unmount();
    f.mount();
    design = await screen.findByRole("region", { name: "Current design text" });
    expect(within(design).getByText(corrected)).toBeInTheDocument();
    expect(within(design).queryByText(first)).not.toBeInTheDocument();
    expect(messages.size).toBe(1);
    expect(legacyPosts).toBe(0);
    expect(
      screen.queryByLabelText("Internal Final Prompt"),
    ).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "No, I'm finished" }));
    expect(await screen.findByLabelText("Internal Final Prompt")).toHaveValue(
      corrected,
    );
    expect(legacyPosts).toBe(0);
    const clipboard = vi.fn().mockResolvedValue(undefined);
    const descriptor = Object.getOwnPropertyDescriptor(navigator, "clipboard");
    Object.defineProperty(navigator, "clipboard", {
      configurable: true,
      value: { writeText: clipboard },
    });
    try {
      const copy = screen.getByRole("button", { name: "Copy full prompt" });
      await waitFor(() => expect(copy).toBeEnabled());
      fireEvent.click(copy);
      await waitFor(() =>
        expect(clipboard).toHaveBeenCalledExactlyOnceWith(corrected),
      );
    } finally {
      if (descriptor) Object.defineProperty(navigator, "clipboard", descriptor);
      else Reflect.deleteProperty(navigator, "clipboard");
    }
  });

  it.each([false, true])(
    "preserves the conflict and explains non-save (lost response: %s)",
    async (lostResponse) => {
      const f = setup();
      let conflict = false;
      const wires: unknown[] = [];
      const frame = {
        source_contract: "jewelai.kb2.native/1.0.0",
        first_turn_hash: "first",
        round_hashes: [],
        revision_id: "r2",
        revision_sha256: "r2-hash",
        native_cycle_id: "cycle1",
        sequence: 1,
        history_root_sha256: "h1",
      };
      const question = () => ({
        id: conflict ? "q2" : "q1",
        target: "construction.closure_type",
        text: "Which closure?",
        can_skip: true,
        options: [
          { id: "screw", label: "Screw-back", value: "screw_back" },
          { id: "push", label: "Push-back", value: "push_back" },
        ],
      });
      server.use(
        http.get(`${prefix}/conversation`, () =>
          HttpResponse.json({
            schema_version: "1.0.0",
            session_id: "session",
            revision: { revision_id: "r2", design: {} },
            events: [],
            state: {
              schema_version: "4.0.0",
              contract_profile: frame.source_contract,
              current_frame: {
                ...frame,
                sequence: conflict ? 2 : 1,
                history_root_sha256: conflict ? "h2" : "h1",
              },
              description: "White gold earrings.",
              capabilities: { correct: true, clarify: true, complete: false },
              question: question(),
              pending: [],
            },
          }),
        ),
        http.post(`${prefix}/clarification-answers`, async ({ request }) => {
          const wire = await request.json();
          wires.push(wire);
          expect(wire).toMatchObject({
            selected_option_id: "screw",
            content: "Push-back",
          });
          conflict = true;
          if (lostResponse && wires.length === 1) return HttpResponse.error();
          return HttpResponse.json({
            schema_version: "4.0.0",
            outcome: "CLARIFY",
            replayed: wires.length > 1,
          });
        }),
      );
      f.mount();
      const field = await screen.findByRole("textbox", {
        name: "Your parameter value",
      });
      fireEvent.change(
        screen.getByRole("combobox", { name: "Parameter / decision" }),
        { target: { value: "screw" } },
      );
      fireEvent.change(field, { target: { value: "Push-back" } });
      fireEvent.click(screen.getByRole("button", { name: "Save answer" }));
      await waitFor(() => expect(conflict).toBe(true));
      await waitFor(() =>
        expect(
          screen.getByRole("button", { name: "Save answer" }),
        ).toBeEnabled(),
      );
      if (lostResponse) {
        const retry = await screen.findByRole("button", {
          name: "Retry last action",
        });
        await waitFor(() => expect(retry).toBeEnabled());
        fireEvent.click(retry);
        await waitFor(() =>
          expect(
            screen.queryByRole("button", { name: "Retry last action" }),
          ).not.toBeInTheDocument(),
        );
        expect(wires).toHaveLength(2);
        expect(wires[1]).toEqual(wires[0]);
      } else {
        expect(wires).toHaveLength(1);
      }
      expect(screen.getByRole("alert")).toHaveTextContent(
        "Which answer did you mean",
      );
      expect(
        screen.getByRole("combobox", { name: "Parameter / decision" }),
      ).toHaveValue("screw");
      expect(
        screen.getByRole("textbox", { name: "Your parameter value" }),
      ).toHaveValue("Push-back");
      expect(
        screen.getByRole("region", { name: "Current design text" }),
      ).toHaveTextContent("White gold earrings.");
    },
  );
});
