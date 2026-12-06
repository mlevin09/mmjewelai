import { useState, useEffect } from "react";
import { Link } from "react-router-dom";
import { ApiClient, ApiError } from "./api";

export type LlmProfile = {
  profile_id: string;
  provider: string;
  model: string;
  status: "running" | "stopped" | "unavailable" | "unknown";
  approved: boolean;
};

export type LlmAdminSnapshot = {
  revision: string;
  active_profile: string | null;
  profiles: LlmProfile[];
  switching: boolean;
  serving_profile?: string | null;
  serving_provider?: string | null;
  serving_model?: string | null;
  verification?: string;
  knowledge?: {
    status: string;
    configured_release_id?: string | null;
    verified_release_id?: string | null;
    verified_checksum?: string | null;
  };
};

export function LlmAdminPage({ api }: { api: ApiClient }) {
  const [snapshot, setSnapshot] = useState<LlmAdminSnapshot | null>(null);
  const [selected, setSelected] = useState("disabled");
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [confirm, setConfirm] = useState(false);
  const [needsRefresh, setNeedsRefresh] = useState(false);
  const [transportChecking, setTransportChecking] = useState(false);
  const [transportResult, setTransportResult] = useState("");

  async function checkQwenTransport() {
    setTransportChecking(true);
    setTransportResult("");
    try {
      const result = await api.request<{ fixed_qwen_transport?: unknown }>(
        "/v1/admin/runtime",
        { method: "GET", cache: "no-store" },
      );
      setTransportResult(
        result.fixed_qwen_transport === "verified"
          ? "API-to-Qwen HTTPS verified. This does not activate Qwen."
          : result.fixed_qwen_transport === "not_configured"
            ? "Fixed Qwen transport is not configured."
            : "API-to-Qwen HTTPS is not verified.",
      );
    } catch (e: unknown) {
      setTransportResult(
        e instanceof ApiError && (e.status === 401 || e.status === 403)
          ? "Only authorized platform operators can check Qwen transport."
          : "Could not check Qwen transport.",
      );
    } finally {
      setTransportChecking(false);
    }
  }

  async function reload() {
    setError("");
    const data = await api.request<LlmAdminSnapshot>("/v1/admin/llm");
    setSnapshot(data);
    setSelected(data.active_profile ?? "disabled");
    setConfirm(false);
    setNotice("");
    setNeedsRefresh(false);
  }

  useEffect(() => {
    let active = true;
    api
      .request<LlmAdminSnapshot>("/v1/admin/llm")
      .then((data) => {
        if (!active) return;
        setSnapshot(data);
        setSelected(data.active_profile ?? "disabled");
      })
      .catch((e: unknown) => {
        if (!active) return;
        setError(
          e instanceof ApiError && (e.status === 401 || e.status === 403)
            ? "Only authorized platform operators can manage LLM models."
            : "The model management service is unavailable.",
        );
      })
      .finally(() => {
        if (active) setLoading(false);
      });
    return () => {
      active = false;
    };
  }, [api]);

  const candidate = snapshot?.profiles.find((p) => p.profile_id === selected);
  const unchanged = selected === (snapshot?.active_profile ?? "disabled");
  const maySwitch =
    !busy &&
    !loading &&
    !needsRefresh &&
    !snapshot?.switching &&
    !unchanged &&
    (selected === "disabled" ||
      (Boolean(candidate?.approved) &&
        (candidate?.status === "running" || candidate?.status === "stopped")));

  async function activate() {
    if (!snapshot || !confirm || !maySwitch) return;
    setBusy(true);
    setError("");
    setNotice("");
    try {
      const result = await api.request<LlmAdminSnapshot>(
        "/v1/admin/llm/activate",
        {
          method: "POST",
          body: JSON.stringify({
            profile_id: selected,
            expected_revision: snapshot.revision,
          }),
        },
      );
      setSnapshot(result);
      setSelected(result.active_profile ?? "disabled");
      setConfirm(false);
      setNotice(
        result.switching
          ? "Switch accepted. Refresh to confirm active runtime."
          : result.active_profile === null ||
              result.active_profile === "disabled"
            ? "Conversational LLM disabled — no active model."
            : result.active_profile === selected
              ? "Active model confirmed by the server."
              : "Server returned a different active model. Refresh to verify its status.",
      );
    } catch (e) {
      setError(
        e instanceof ApiError && e.status === 409
          ? "Model configuration changed. Refresh before retrying."
          : e instanceof ApiError && e.status === 403
            ? "You are not authorized to change the active model."
            : "Switch outcome is unconfirmed. Refresh model status before taking another action.",
      );
      setConfirm(false);
      if (!(e instanceof ApiError) || (e.status !== 409 && e.status !== 403)) {
        setNeedsRefresh(true);
      }
    } finally {
      setBusy(false);
    }
  }

  return (
    <main className="page llm-admin-page">
      <Link to="/">← Workspace</Link>
      <p className="eyebrow">PLATFORM OPERATIONS</p>
      <h1>LLM configuration</h1>
      <p>
        Choose one active conversational model for this environment. Registered
        models are not automatically running or receiving requests.
      </p>
      {loading && <p role="status">Loading registered models…</p>}
      {error && <p role="alert">{error}</p>}
      {notice && <p role="status">{notice}</p>}
      {snapshot && (
        <section className="panel" aria-label="LLM model selection">
          <div className="list-row">
            <div>
              <h2>Selected model</h2>
              <p>{snapshot.active_profile || "Disabled — no active model"}</p>
            </div>
            <span className="badge">
              {snapshot.switching
                ? "Switching"
                : snapshot.active_profile === null ||
                    snapshot.active_profile === "disabled"
                  ? "No active model"
                  : "One active profile"}
            </span>
          </div>
          {snapshot.verification && (
            <p>
              Verified serving route:{" "}
              {snapshot.serving_profile
                ? `${snapshot.serving_provider} · ${snapshot.serving_model} · ${snapshot.serving_profile}`
                : "Unverified / disabled"}
            </p>
          )}
          {snapshot.knowledge && (
            <div>
              <h2>Knowledge Library 2.0</h2>
              <p>
                Configured release:{" "}
                {snapshot.knowledge.configured_release_id || "None"}
              </p>
              <p>
                Verified release:{" "}
                {snapshot.knowledge.verified_release_id || "Unverified"}
              </p>
              <p>Status: {snapshot.knowledge.status}</p>
              {snapshot.knowledge.verified_checksum && (
                <code>{snapshot.knowledge.verified_checksum}</code>
              )}
            </div>
          )}
          <section aria-label="Qwen transport">
            <button
              type="button"
              className="quiet"
              disabled={transportChecking || busy}
              onClick={() => void checkQwenTransport()}
            >
              {transportChecking
                ? "Checking Qwen transport…"
                : "Check Qwen transport"}
            </button>
            {transportResult && <p role="status">{transportResult}</p>}
          </section>
          <fieldset disabled={busy || snapshot.switching}>
            <legend>Available configurations</legend>
            {snapshot.profiles.map((profile) => (
              <label className="llm-admin-option" key={profile.profile_id}>
                <input
                  type="radio"
                  name="llm-profile"
                  value={profile.profile_id}
                  checked={selected === profile.profile_id}
                  disabled={
                    !profile.approved ||
                    !["running", "stopped"].includes(profile.status)
                  }
                  onChange={() => {
                    setSelected(profile.profile_id);
                    setConfirm(false);
                    setNotice("");
                  }}
                />
                <span>
                  <strong>{profile.model}</strong>
                  <small>
                    {profile.profile_id} · {profile.provider} ·{" "}
                    {profile.provider === "openai" &&
                    profile.status === "stopped"
                      ? "Not routed"
                      : profile.status}
                    {!profile.approved ? " · Not approved" : ""}
                  </small>
                </span>
                {profile.profile_id === snapshot.active_profile && (
                  <span className="badge">Current</span>
                )}
              </label>
            ))}
            <label className="llm-admin-option">
              <input
                type="radio"
                name="llm-profile"
                value="disabled"
                checked={selected === "disabled"}
                onChange={() => {
                  setSelected("disabled");
                  setConfirm(false);
                  setNotice("");
                }}
              />
              <span>
                <strong>Disable conversational LLM</strong>
                <small>Maintenance mode · no model receives new requests</small>
              </span>
            </label>
            {!snapshot.profiles.length && (
              <p>No approved models are registered in this environment.</p>
            )}
          </fieldset>
          {!unchanged && (
            <label className="llm-admin-confirm">
              <input
                type="checkbox"
                checked={confirm}
                onChange={(event) => setConfirm(event.target.checked)}
              />
              {selected === "disabled"
                ? "Disable conversational inference."
                : candidate
                  ? `Switch new requests to ${candidate.model}.`
                  : "Selected model is not available."}{" "}
              Existing pending requests will retain their original model
              identity.
            </label>
          )}
          <div className="studio-first-turn-actions">
            <button
              type="button"
              disabled={!maySwitch || !confirm}
              onClick={() => void activate()}
            >
              {busy ? "Switching…" : "Activate selected model"}
            </button>
            <button
              type="button"
              className="quiet"
              disabled={busy}
              onClick={() => {
                setBusy(true);
                void reload()
                  .catch(() => setError("Could not refresh model status."))
                  .finally(() => setBusy(false));
              }}
            >
              Refresh status
            </button>
          </div>
          <p className="notice">
            Model choice is environment-wide. Activation must be authorized and
            performed atomically by the server. Changing this page cannot grant
            permissions or start an unapproved runtime.
          </p>
        </section>
      )}
    </main>
  );
}
