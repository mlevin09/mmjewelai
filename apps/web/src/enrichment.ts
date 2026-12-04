import { ApiClient, ApiError } from "./api";
import type { DesignRevision, Session } from "./types";

export type Decision =
  "SELECT_OPTION" | "ACCEPT" | "REJECT" | "SKIP" | "UNKNOWN";
export interface Frame {
  revision_id: string;
  enrichment_cycle_id: string;
  enrichment_cycle_number: number;
  enrichment_result_hash: string;
  plan_id: string;
  plan_hash: string;
  history_root_sha256: string;
  revision_sha256: string;
}
export interface NativeQuestion {
  clarification_id: string;
  semantic_question_id?: string;
  text: string;
  category: string;
  cause_id?: string;
  allowed_decisions?: Decision[];
  options: { value: string; label: string; option_id?: string }[];
}
export type Question =
  | {
      question_kind: "NATIVE";
      retained_base: "L" | "F";
      native_question: NativeQuestion;
    }
  | {
      question_kind: "KEEP_RELEASE";
      offer: {
        offer_id: string;
        intent_id: string;
        rendered_question: string;
        requested_value_sha256: string;
        allowed_decisions: ("ACCEPT" | "REJECT")[];
      };
    };
export interface EnrichmentState {
  schema_version: "3.0.0";
  retained_base: "L" | "F";
  extension_profile: string | null;
  continuation_enabled: boolean;
  current_frame: Frame;
  questions: Question[];
  status: string;
  description: { text: string };
  protection_projection: {
    roots: { source_wording: string; [key: string]: unknown }[];
    pending_requests: {
      intent_id: string;
      status: string;
      [key: string]: unknown;
    }[];
  };
  native_frontier: null | {
    frontier_core: {
      cause_states: {
        cause_id: string;
        status: string;
        offer_state: string;
        availability_target_ref: { concrete_target: string };
      }[];
    };
  };
}
export interface Kb2Frame {
  source_contract: "jewelai.kb2.native/1.0.0";
  first_turn_hash: string;
  round_hashes: string[];
  revision_id: string;
  revision_sha256: string;
  native_cycle_id: string | null;
  sequence: number;
  history_root_sha256: string;
}

export interface Kb2Question {
  id: string;
  target: string;
  text: string;
  options: { id: string; label: string }[];
  can_skip: boolean;
}

export interface Kb2PendingChange {
  intent_id: string;
  offer_id: string;
  target: string;
  value: unknown;
}

export interface Kb2ResumeCause {
  cause_id: string;
  resume_kind: "KEEP_RELEASE" | "NATIVE";
  target: string;
}

export interface Kb2Completion {
  schema_version: "4.0.0";
  current_frame: Kb2Frame;
  status: "EDITING" | "FINAL";
  final_output: {
    source_frame: Kb2Frame;
    prompt_text: string;
    readiness: string;
  } | null;
}

export interface Kb2EnrichmentState {
  schema_version: "4.0.0";
  contract_profile: "jewelai.kb2.native/1.0.0";
  current_frame: Kb2Frame;
  description: string;
  question?: Kb2Question | null;
  pending?: Kb2PendingChange[];
  resumable?: Kb2ResumeCause[];
  capabilities: {
    correct: boolean;
    clarify: boolean;
    resume: boolean;
    final_output: boolean;
    complete: boolean;
  };
}

export interface Conversation<State = EnrichmentState> {
  schema_version: "1.0.0";
  session_id: string;
  revision: Omit<DesignRevision, "schema_version"> & {
    schema_version: "1.0.0" | "1.1.0" | "1.2.0";
  };
  state: State | null;
  events: {
    event_id: string;
    kind: "user" | "question" | "decision";
    created_at: string;
    text: string;
    outcome: string | null;
    message_id: string | null;
  }[];
}
export type StudioConversation = Conversation<
  EnrichmentState | Kb2EnrichmentState
>;

/** Immutable ST-01 receipt; never substitute its historical facts for current State. */
export interface FirstTurnRead {
  schema_version: "1.0.0";
  receipt: {
    schema_version: "1.0.0";
    binding: {
      contract_version: "jewelai.st01.first-turn/1.0.0";
      organization_id: string;
      session_id: string;
      message_id: string;
      message_sha256: string;
      parent_revision_id: string;
      result_revision_id: string;
      enrichment_cycle_id: string;
      parser_version: string;
      parse_sha256: string;
      knowledge_binding: Record<string, unknown>;
      selection_eligible: boolean;
      facts: {
        target: "jewelry_type" | "metal.material" | "metal.color";
        value: string;
        candidate_id: string;
        start: number;
        end: number;
        text: string;
        mapping_ids: string[];
      }[];
    };
    reply_origin: "deterministic_fallback";
    reply_text: string;
    created_at: string;
    content_hash: string;
  };
  is_current_revision: boolean;
  current_revision_id: string;
}

/** Persisted US-01 schema2 turn, distinct from historical ST-01. */
export interface NaturalTurnRead {
  schema_version: "2.0.0";
  commit_status: "committed";
  delivery_status: "pending" | "delivered";
  evidence: {
    message_id: string;
    request: {
      turn_id: string;
      expected_revision_id: string;
      original_text: string;
      selections?: { target: string; value: string }[];
    };
    [key: string]: unknown;
  };
  input_hash: string;
  delivered_reply: null | {
    origin: "model" | "fallback";
    text: string;
    failure_code?: string | null;
    [key: string]: unknown;
  };
  current_revision: Record<string, unknown> & { revision_id: string };
  current_brief: string;
  is_current_revision: boolean;
}
export interface NaturalTurnOptions {
  schema_version: "2.0.0";
  model_configured: boolean;
  locale: "en" | "ru";
  options: { value: string; label: string; mapping_id: string }[];
}

export interface FinalOutput {
  description: { text: string };
  internal_final_prompt: {
    prompt_text: string;
    readiness: string;
    [key: string]: unknown;
  };
}

export interface CompletionContext {
  schema_version: "completion-context/1.0.0";
  status: "AWAITING_COMPLETION";
  expected_frame: Frame;
  question: {
    question_id: string;
    text: string;
    choices: ("YES" | "NO")[];
  };
}
export interface CompletionPromptV6 {
  schema_version: "6.0.0";
  prompt_text: string;
  readiness: "READY" | "READY_WITH_UNRESOLVED";
  policy_sha256: string;
  effective_parameters: { concrete_target: string; value: unknown }[];
  parameter_sources: Record<string, Record<string, unknown>>;
  assumptions: {
    target_path: string;
    proposed_value: unknown;
    rule_id: string;
    rule_version: string;
    rationale: string;
  }[];
  omitted_targets: string[];
}
export interface CompletionResult {
  schema_version: "1.0.0";
  completion_id: string;
  status: "FINAL" | "EDITING";
  is_current: boolean;
  replayed: boolean;
  expected_frame: Frame;
  final_prompt: CompletionPromptV6 | null;
  content_hash: string;
  question: CompletionContext["question"];
}
export type CompletionView = CompletionContext | CompletionResult;

type PendingKb2Command = {
  fingerprint: string;
  route: string;
  body: {
    schema_version: "4.0.0";
    source_mode: "inline-content/1.0.0";
    request_id: string;
    message_id: string;
    content: string;
    expected_head: Kb2EnrichmentState["current_frame"];
  };
  responseReceived: boolean;
};

export class PendingKb2RetryRequired extends Error {}
export class PendingKb2StorageUnavailable extends Error {}

/** Wire existing server commands; never interpret text or compute authority/hash evidence. */
export class EnrichmentClient {
  readonly path: string;
  constructor(
    readonly api: ApiClient,
    readonly organizationId: string,
    readonly sessionId: string,
    principalScope?: string,
  ) {
    this.path = `/v1/sessions/${sessionId}/prompt-enrichment`;
    this.pendingStorageKey = principalScope
      ? "jewelai.kb2.pending:" +
        JSON.stringify([
          api.requestOrigin,
          principalScope,
          organizationId,
          sessionId,
        ])
      : null;
  }
  read() {
    return this.api.request<StudioConversation>(`${this.path}/conversation`, {
      organizationId: this.organizationId,
    });
  }
  message(content: string) {
    return this.api.request<{ message_id: string }>(
      `/sessions/${this.sessionId}/messages`,
      {
        organizationId: this.organizationId,
        method: "POST",
        body: JSON.stringify({ content }),
      },
    );
  }
  post(route: string, body: object) {
    return this.api.request<unknown>(`${this.path}/${route}`, {
      organizationId: this.organizationId,
      method: "POST",
      body: JSON.stringify(body),
    });
  }
  private pendingKb2Command: PendingKb2Command | null = null;
  private readonly pendingStorageKey: string | null;

  private readPendingKb2(): PendingKb2Command | null {
    if (!this.pendingKb2Command && this.pendingStorageKey) {
      try {
        const raw = sessionStorage.getItem(this.pendingStorageKey);
        if (raw) {
          const p = JSON.parse(raw) as PendingKb2Command;
          const uuid = /^[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}$/i;
          if (
            typeof p?.route === "string" &&
            /^(corrections|clarification-answers|completions|clarifications\/[A-Za-z0-9%_-]+\/resume)$/.test(
              p.route,
            ) &&
            typeof p.fingerprint === "string" &&
            p.body?.schema_version === "4.0.0" &&
            p.body.source_mode === "inline-content/1.0.0" &&
            p.body.expected_head?.source_contract ===
              "jewelai.kb2.native/1.0.0" &&
            uuid.test(p.body.request_id) &&
            uuid.test(p.body.message_id) &&
            typeof p.body.content === "string"
          ) {
            // The server still authenticates the principal and verifies the exact frame.
            this.pendingKb2Command = { ...p, responseReceived: false };
          }
        }
      } catch {
        // Do not write a new command without durable tab storage below.
      }
    }
    return this.pendingKb2Command;
  }

  hasPendingKb2Command() {
    return this.readPendingKb2() !== null;
  }

  private clearPendingKb2Command() {
    if (this.pendingStorageKey)
      sessionStorage.removeItem(this.pendingStorageKey);
    this.pendingKb2Command = null;
  }

  confirmKb2CommandPresented() {
    if (this.pendingKb2Command?.responseReceived) this.clearPendingKb2Command();
  }

  private async postPendingKb2(pending: PendingKb2Command) {
    try {
      const result = await this.post(pending.route, pending.body);
      pending.responseReceived = true;
      return result;
    } catch (error) {
      if (
        error instanceof ApiError &&
        [400, 409, 422].includes(error.status) &&
        this.pendingKb2Command === pending
      ) {
        this.clearPendingKb2Command();
      }
      throw error;
    }
  }

  async retryPendingKb2() {
    const pending = this.readPendingKb2();
    if (!pending) throw new Error("No pending KB2 command");
    const result = await this.postPendingKb2(pending);
    return {
      result,
      nativeAnswer:
        pending.route === "clarification-answers" &&
        "question_id" in pending.body,
    };
  }

  private async kb2Command(
    state: Kb2EnrichmentState,
    capability: "correct" | "clarify" | "resume" | "complete",
    route: string,
    content: string,
    extra: object = {},
  ) {
    const fingerprint = JSON.stringify([route, content, extra]);
    const existing = this.readPendingKb2();
    if (existing) {
      if (existing.fingerprint !== fingerprint)
        throw new PendingKb2RetryRequired();
      // Replay is checked before CAS; keep the original frame across refresh or reload.
      return this.postPendingKb2(existing);
    }
    if (
      state.contract_profile !== "jewelai.kb2.native/1.0.0" ||
      !state.capabilities[capability]
    ) {
      throw new Error("The required KB2 command capability is unavailable");
    }
    const pending: PendingKb2Command = {
      route,
      fingerprint,
      responseReceived: false,
      body: {
        schema_version: "4.0.0",
        request_id: crypto.randomUUID(),
        message_id: crypto.randomUUID(),
        expected_head: state.current_frame,
        source_mode: "inline-content/1.0.0",
        content,
        ...extra,
      },
    };
    if (this.pendingStorageKey) {
      try {
        sessionStorage.setItem(this.pendingStorageKey, JSON.stringify(pending));
      } catch {
        throw new PendingKb2StorageUnavailable();
      }
    }
    this.pendingKb2Command = pending;
    return this.postPendingKb2(pending);
  }

  answerKb2(
    state: Kb2EnrichmentState,
    content: string,
    answer: {
      decision: "SELECT_OPTION" | "SKIP" | "UNKNOWN" | "ACCEPT" | "REJECT";
      question_id?: string;
      selected_option_id?: string;
      offer_id?: string;
    },
  ) {
    return this.kb2Command(
      state,
      "clarify",
      "clarification-answers",
      content,
      answer,
    );
  }

  resumeKb2(state: Kb2EnrichmentState, cause: Kb2ResumeCause, content: string) {
    return this.kb2Command(
      state,
      "resume",
      `clarifications/${encodeURIComponent(cause.cause_id)}/resume`,
      content,
      {
        resume_kind: cause.resume_kind,
        cause_id: cause.cause_id,
      },
    );
  }

  completeKb2(state: Kb2EnrichmentState, choice: "YES" | "NO") {
    return this.kb2Command(state, "complete", "completions", choice, {
      anything_else: choice,
    });
  }

  currentKb2Completion() {
    return this.api.request<Kb2Completion>(`${this.path}/completions/current`, {
      organizationId: this.organizationId,
      cache: "no-store",
    });
  }

  async send(session: Session, snapshot: StudioConversation, content: string) {
    const s = snapshot.state;
    if (s?.schema_version === "4.0.0") {
      return this.kb2Command(s, "correct", "corrections", content);
    }
    const message = await this.message(content);
    if (!s)
      return this.post("initial", {
        ...(session.artifacts.questions === "2.0.0"
          ? { schema_version: "2.0.0" }
          : {}),
        expected_revision_id: snapshot.revision.revision_id,
        message_id: message.message_id,
      });
    return this.post("corrections", {
      ...this.nativeFrame(s),
      message_id: message.message_id,
    });
  }
  naturalOptions() {
    return this.api.request<NaturalTurnOptions>(
      `${this.path}/first-turn/options`,
      {
        organizationId: this.organizationId,
        cache: "no-store",
      },
    );
  }
  naturalTurn() {
    return this.api.request<NaturalTurnRead | FirstTurnRead>(
      `${this.path}/first-turn?turn_version=2.0.0`,
      {
        organizationId: this.organizationId,
        cache: "no-store",
      },
    );
  }
  startNaturalTurn(
    snapshot: Pick<StudioConversation, "revision">,
    originalText: string,
    turnId: string,
    selection?: string,
    expectedRevisionId?: string,
  ) {
    return this.api.request<NaturalTurnRead>(`${this.path}/first-turn`, {
      organizationId: this.organizationId,
      method: "POST",
      body: JSON.stringify({
        schema_version: "2.0.0",
        turn_id: turnId,
        expected_revision_id:
          expectedRevisionId ?? snapshot.revision.revision_id,
        original_text: originalText,
        selections: selection
          ? [{ target: "jewelry_type", value: selection }]
          : [],
      }),
    });
  }
  firstTurn() {
    return this.api.request<FirstTurnRead>(`${this.path}/first-turn`, {
      organizationId: this.organizationId,
      cache: "no-store",
    });
  }
  async startFirstTurn(
    snapshot: Pick<StudioConversation, "revision">,
    content: string,
  ) {
    const message = await this.api.request<{ message_id: string }>(
      `${this.path}/first-turn/messages`,
      {
        organizationId: this.organizationId,
        method: "POST",
        body: JSON.stringify({
          schema_version: "1.0.0",
          expected_revision_id: snapshot.revision.revision_id,
          content,
        }),
      },
    );
    return this.api.request<FirstTurnRead>(`${this.path}/first-turn`, {
      organizationId: this.organizationId,
      method: "POST",
      body: JSON.stringify({
        schema_version: "1.0.0",
        message_id: message.message_id,
        expected_revision_id: snapshot.revision.revision_id,
      }),
    });
  }
  private nativeFrame(s: EnrichmentState) {
    const f = s.current_frame;
    if (s.extension_profile)
      return {
        schema_version: "3.0.0",
        request_id: crypto.randomUUID(),
        expected_head: f,
      };
    return {
      ...(s.retained_base === "F"
        ? {
            schema_version: "2.0.0",
            expected_enrichment_cycle_id: f.enrichment_cycle_id,
            expected_enrichment_result_hash: f.enrichment_result_hash,
            expected_clarification_plan_hash: f.plan_hash,
          }
        : {}),
      expected_revision_id: f.revision_id,
    };
  }
  async answer(
    s: EnrichmentState,
    q: Question,
    decision: Decision,
    option?: NativeQuestion["options"][number],
  ) {
    const wording =
      q.question_kind === "KEEP_RELEASE"
        ? q.offer.rendered_question
        : q.native_question.text;
    // Persist the explicit human action as its Message provenance; it is not a text parse.
    const message = await this.message(
      `${wording}\n${option?.label ?? decision}`,
    );
    const f = s.current_frame;
    if (q.question_kind === "KEEP_RELEASE")
      return this.post("clarification-answers", {
        schema_version: "3.0.0",
        answer_kind: "KEEP_RELEASE",
        answer_id: crypto.randomUUID(),
        message_id: message.message_id,
        expected_head: f,
        clarification_plan_id: f.plan_id,
        clarification_id: q.offer.offer_id,
        intent_id: q.offer.intent_id,
        requested_value_sha256: q.offer.requested_value_sha256,
        decision,
      });
    const common = {
      answer_id: crypto.randomUUID(),
      message_id: message.message_id,
      clarification_plan_id: f.plan_id,
      clarification_id: q.native_question.clarification_id,
    };
    const native = {
      retained_base: s.retained_base,
      decision,
      selected_option: option?.value ?? null,
      ...(s.retained_base === "F"
        ? { selected_option_id: option?.option_id ?? null }
        : {}),
    };
    if (s.extension_profile)
      return this.post("clarification-answers", {
        ...common,
        schema_version: "3.0.0",
        answer_kind: "NATIVE",
        expected_head: f,
        native,
      });
    return this.post("clarification-answers", {
      ...common,
      decision,
      selected_option: option?.value ?? null,
      expected_revision_id: f.revision_id,
      ...(s.retained_base === "F"
        ? {
            schema_version: "2.0.0",
            plan_content_hash: f.plan_hash,
            selected_option_id: option?.option_id ?? null,
          }
        : {}),
    });
  }
  async admit(s: EnrichmentState) {
    const message = await this.message(
      "Continue this design using protected continuation.",
    );
    return this.post("continuation-admissions", {
      schema_version: "1.0.0",
      request_id: crypto.randomUUID(),
      message_id: message.message_id,
      expected_head: s.current_frame,
    });
  }
  async resume(s: EnrichmentState, id: string, keep = false) {
    const message = await this.message("Resume this clarification explicitly.");
    const frame = this.nativeFrame(s);
    return this.post(
      `clarifications/${id}/resume`,
      s.extension_profile
        ? {
            ...frame,
            schema_version: "3.0.0",
            request_id: crypto.randomUUID(),
            message_id: message.message_id,
            ...(keep
              ? { resume_kind: "KEEP_RELEASE", intent_id: id }
              : { resume_kind: "NATIVE", retained_base: "F", cause_id: id }),
          }
        : {
            ...frame,
            schema_version: "1.0.0",
            request_id: crypto.randomUUID(),
            message_id: message.message_id,
          },
    );
  }
  currentCompletion() {
    return this.api.request<CompletionView>(
      `${this.path}/completions/current`,
      {
        organizationId: this.organizationId,
      },
    );
  }
  // Keep a submitted command stable across a transport retry; do not create a
  // fresh completion Message when POST reached the server but its response was lost.
  private pendingCompletion: {
    frame: string;
    choice: "YES" | "NO";
    body: {
      schema_version: "1.0.0";
      request_id: string;
      message_id: string;
      expected_frame: Frame;
      anything_else: "YES" | "NO";
    };
  } | null = null;
  async complete(s: EnrichmentState, choice: "YES" | "NO") {
    const frame = JSON.stringify(s.current_frame);
    if (
      !this.pendingCompletion ||
      this.pendingCompletion.frame !== frame ||
      this.pendingCompletion.choice !== choice
    ) {
      const message = await this.message(choice);
      this.pendingCompletion = {
        frame,
        choice,
        body: {
          schema_version: "1.0.0",
          request_id: crypto.randomUUID(),
          message_id: message.message_id,
          expected_frame: s.current_frame,
          anything_else: choice,
        },
      };
    }
    const result = await this.api.request<CompletionResult>(
      `${this.path}/completions`,
      {
        organizationId: this.organizationId,
        method: "POST",
        body: JSON.stringify(this.pendingCompletion.body),
      },
    );
    this.pendingCompletion = null;
    return result;
  }
  final(s: EnrichmentState) {
    return this.api.request<FinalOutput>(
      `${this.path}/final-output?output_version=4.0.0${s.retained_base === "L" ? "&projection=jewelai.legacy-l.compat/1.0.0" : ""}`,
      {
        organizationId: this.organizationId,
        headers: { "If-Match": s.current_frame.history_root_sha256 },
      },
    );
  }
}

// Present only command choices supported by the existing native wire contract.
export function decisions(q: NativeQuestion): Decision[] {
  if (q.allowed_decisions) return q.allowed_decisions;
  return [
    ...(q.options.length ? ["SELECT_OPTION" as const] : []),
    ...(["preference_acceptance", "knowledge_recommendation"].includes(
      q.category,
    )
      ? [
          ...(q.options.length === 1 ? ["ACCEPT" as const] : []),
          "REJECT" as const,
        ]
      : []),
    "SKIP",
    "UNKNOWN",
  ];
}
