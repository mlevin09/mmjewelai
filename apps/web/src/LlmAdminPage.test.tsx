import {
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
} from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { afterEach, describe, expect, it, vi } from "vitest";
import { LlmAdminPage, type LlmAdminSnapshot } from "./LlmAdminPage";
import { ApiError, type ApiClient } from "./api";

afterEach(cleanup);

const initial: LlmAdminSnapshot = {
  revision: "v1",
  active_profile: "qwen17",
  switching: false,
  profiles: [
    {
      profile_id: "qwen17",
      provider: "llama_cpp",
      model: "Qwen3-1.7B",
      status: "running",
      approved: true,
    },
    {
      profile_id: "qwen4",
      provider: "llama_cpp",
      model: "Qwen3-4B",
      status: "stopped",
      approved: true,
    },
    {
      profile_id: "blocked",
      provider: "llama_cpp",
      model: "Experimental",
      status: "unavailable",
      approved: false,
    },
  ],
};

function mount(request: ReturnType<typeof vi.fn>) {
  render(
    <MemoryRouter>
      <LlmAdminPage api={{ request } as unknown as ApiClient} />
    </MemoryRouter>,
  );
}

describe("Admin LLM selection", () => {
  it("shows one active profile and requires confirmation before switching", async () => {
    const request = vi
      .fn()
      .mockResolvedValueOnce(initial)
      .mockResolvedValueOnce({
        ...initial,
        revision: "v2",
        active_profile: "qwen4",
      });
    mount(request);
    expect(await screen.findByText("Qwen3-1.7B")).toBeInTheDocument();
    expect(
      screen.getByRole("button", { name: "Activate selected model" }),
    ).toBeDisabled();
    fireEvent.click(screen.getByRole("radio", { name: /Qwen3-4B/ }));
    expect(
      screen.getByRole("button", { name: "Activate selected model" }),
    ).toBeDisabled();
    fireEvent.click(screen.getByRole("checkbox"));
    fireEvent.click(
      screen.getByRole("button", { name: "Activate selected model" }),
    );
    await waitFor(() =>
      expect(request).toHaveBeenCalledWith("/v1/admin/llm/activate", {
        method: "POST",
        body: JSON.stringify({ profile_id: "qwen4", expected_revision: "v1" }),
      }),
    );
    expect(
      await screen.findByText("Active model confirmed by the server."),
    ).toBeInTheDocument();
    expect(screen.getByText("qwen4")).toBeInTheDocument();
  });

  it("never activates a non-approved or unavailable model", async () => {
    const request = vi.fn().mockResolvedValue(initial);
    mount(request);
    expect(await screen.findByText("Experimental")).toBeInTheDocument();
    expect(screen.getByRole("radio", { name: /Experimental/ })).toBeDisabled();
    expect(
      screen.getByRole("radio", { name: /Disable conversational LLM/ }),
    ).toBeEnabled();
    expect(request).toHaveBeenCalledTimes(1);
  });

  it("confirms disabled mode without claiming an active model", async () => {
    const request = vi
      .fn()
      .mockResolvedValueOnce(initial)
      .mockResolvedValueOnce({
        ...initial,
        active_profile: null,
        revision: "v2",
      });
    mount(request);
    expect(await screen.findByText("Qwen3-1.7B")).toBeInTheDocument();
    fireEvent.click(
      screen.getByRole("radio", { name: /Disable conversational LLM/ }),
    );
    fireEvent.click(screen.getByRole("checkbox"));
    fireEvent.click(
      screen.getByRole("button", { name: "Activate selected model" }),
    );
    expect(
      await screen.findByText("Conversational LLM disabled — no active model."),
    ).toBeInTheDocument();
    expect(screen.getByText("No active model")).toBeInTheDocument();
    expect(
      screen.queryByText("Active model confirmed by the server."),
    ).not.toBeInTheDocument();
  });

  it("does not falsely confirm a different returned active model", async () => {
    const request = vi
      .fn()
      .mockResolvedValueOnce(initial)
      .mockResolvedValueOnce({
        ...initial,
        active_profile: "qwen17",
        revision: "v2",
      });
    mount(request);
    expect(await screen.findByText("Qwen3-1.7B")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("radio", { name: /Qwen3-4B/ }));
    fireEvent.click(screen.getByRole("checkbox"));
    fireEvent.click(
      screen.getByRole("button", { name: "Activate selected model" }),
    );
    expect(
      await screen.findByText(
        "Server returned a different active model. Refresh to verify its status.",
      ),
    ).toBeInTheDocument();
    expect(
      screen.queryByText("Active model confirmed by the server."),
    ).not.toBeInTheDocument();
  });

  it("clears an obsolete activation notice after refresh", async () => {
    const request = vi
      .fn()
      .mockResolvedValueOnce(initial)
      .mockResolvedValueOnce({
        ...initial,
        active_profile: null,
        revision: "v2",
      })
      .mockResolvedValueOnce({ ...initial, revision: "v3" });
    mount(request);
    expect(await screen.findByText("Qwen3-1.7B")).toBeInTheDocument();
    fireEvent.click(
      screen.getByRole("radio", { name: /Disable conversational LLM/ }),
    );
    fireEvent.click(screen.getByRole("checkbox"));
    fireEvent.click(
      screen.getByRole("button", { name: "Activate selected model" }),
    );
    expect(
      await screen.findByText("Conversational LLM disabled — no active model."),
    ).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Refresh status" }));
    await waitFor(() => expect(screen.getByText("qwen17")).toBeInTheDocument());
    expect(
      screen.queryByText("Conversational LLM disabled — no active model."),
    ).not.toBeInTheDocument();
    expect(screen.getByText("One active profile")).toBeInTheDocument();
  });

  it("treats lost activation response as unconfirmed and blocks retry until refresh", async () => {
    const request = vi
      .fn()
      .mockResolvedValueOnce(initial)
      .mockRejectedValueOnce(new Error("response lost"))
      .mockResolvedValueOnce({
        ...initial,
        revision: "v2",
        active_profile: "qwen4",
      });
    mount(request);
    expect(await screen.findByText("Qwen3-1.7B")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("radio", { name: /Qwen3-4B/ }));
    fireEvent.click(screen.getByRole("checkbox"));
    fireEvent.click(
      screen.getByRole("button", { name: "Activate selected model" }),
    );
    expect(await screen.findByRole("alert")).toHaveTextContent(
      "Switch outcome is unconfirmed. Refresh model status before taking another action.",
    );
    expect(
      screen.getByRole("button", { name: "Activate selected model" }),
    ).toBeDisabled();
    fireEvent.click(screen.getByRole("button", { name: "Refresh status" }));
    expect(await screen.findByText("qwen4")).toBeInTheDocument();
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
    expect(
      screen.getByRole("button", { name: "Activate selected model" }),
    ).toBeDisabled();
    expect(request).toHaveBeenCalledTimes(3);
  });

  it("does not reveal configuration when API denies operator authorization", async () => {
    const request = vi
      .fn()
      .mockRejectedValue(new ApiError(403, "forbidden", "Forbidden"));
    mount(request);
    expect(await screen.findByRole("alert")).toHaveTextContent(
      "Only authorized platform operators",
    );
    expect(
      screen.queryByRole("button", { name: "Activate selected model" }),
    ).not.toBeInTheDocument();
  });
  it("shows disabled mode as selected when the server has no active model", async () => {
    const request = vi
      .fn()
      .mockResolvedValue({ ...initial, active_profile: null });
    mount(request);
    expect(
      await screen.findByText("Disabled — no active model"),
    ).toBeInTheDocument();
    expect(screen.getByText("No active model")).toBeInTheDocument();
    expect(screen.queryByText("One active profile")).not.toBeInTheDocument();
    expect(
      screen.getByRole("radio", { name: /Disable conversational LLM/ }),
    ).toBeChecked();
    expect(
      screen.queryByText(/Switch new requests to undefined/),
    ).not.toBeInTheDocument();
    expect(
      screen.getByRole("button", { name: "Activate selected model" }),
    ).toBeDisabled();
    expect(request).toHaveBeenCalledTimes(1);
  });
});
