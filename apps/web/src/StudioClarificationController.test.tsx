import "@testing-library/jest-dom/vitest";
import {
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
} from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { StudioClarificationController } from "./StudioClarificationController";
import { type ClarificationView } from "./StudioClarificationRound";

afterEach(cleanup);
const first: ClarificationView = {
  revision: "r1",
  saved: [{ field: "material", label: "Material", value: "Gold" }],
  question: {
    id: "q1",
    text: "What finish?",
    options: [{ id: "a", label: "Polished" }],
    canSkip: true,
  },
};
const resolved: ClarificationView = {
  revision: "r2",
  saved: [
    ...first.saved,
    { field: "finish", label: "Finish", value: "Polished" },
  ],
  reply: "Polished finish is saved.",
};

describe("Studio clarification controller", () => {
  it("keeps the request identity on a retry and shows only a verified response", async () => {
    const read = vi.fn(async () => first);
    const send = vi
      .fn()
      .mockRejectedValueOnce(new Error("response not received"))
      .mockResolvedValueOnce(resolved);
    render(
      <StudioClarificationController transport={{ read, send }} locale="en" />,
    );
    const field = await screen.findByRole("textbox");
    fireEvent.change(field, { target: { value: "Polished" } });
    fireEvent.click(screen.getByRole("button", { name: "Send" }));
    expect(await screen.findByRole("alert")).toBeInTheDocument();
    expect(field).toHaveValue("Polished");
    expect(screen.getAllByRole("definition")).toHaveLength(1);
    fireEvent.click(screen.getByRole("button", { name: "Send" }));
    expect(await screen.findByText(resolved.reply!)).toBeInTheDocument();
    expect(send).toHaveBeenCalledTimes(2);
    expect(send.mock.calls[0]).toEqual(send.mock.calls[1]);
    expect(screen.getByRole("textbox")).toBe(field);
    await waitFor(() => expect(field).toHaveValue(""));
    expect(screen.queryByRole("combobox")).not.toBeInTheDocument();
  });

  it("recovers a retained reply after reload using only its server turn ID", async () => {
    const send = vi.fn();
    const retryDelivery = vi.fn(async () => resolved);
    render(
      <StudioClarificationController
        transport={{
          read: async () => ({
            ...first,
            pendingDeliveryId: "retained-command",
            question: undefined,
          }),
          send,
          retryDelivery,
        }}
        locale="en"
      />,
    );
    await screen.findByText(/The reply is pending/);
    expect(screen.getByRole("textbox")).toBeDisabled();
    fireEvent.click(screen.getByRole("button", { name: "Retry reply" }));
    expect(await screen.findByText(resolved.reply!)).toBeInTheDocument();
    expect(retryDelivery).toHaveBeenCalledExactlyOnceWith("retained-command");
    expect(send).not.toHaveBeenCalled();
    expect(screen.getByRole("textbox")).toBeEnabled();
  });

  it("keeps a submitted draft through 202 and clears it only after retained delivery", async () => {
    const pending = { ...first, pendingDeliveryId: "retained-command" };
    const read = vi.fn(async () => first);
    const send = vi.fn(async () => pending);
    const retryDelivery = vi.fn(async () => resolved);
    render(
      <StudioClarificationController
        transport={{ read, send, retryDelivery }}
        locale="en"
      />,
    );
    const input = await screen.findByRole("textbox");
    fireEvent.change(input, { target: { value: "A draft I sent" } });
    fireEvent.change(screen.getByRole("combobox"), { target: { value: "a" } });
    fireEvent.click(screen.getByRole("button", { name: "Send" }));
    await screen.findByText(/The reply is pending/);
    expect(input).toHaveValue("A draft I sent");
    expect(screen.getByRole("combobox")).toHaveValue("a");
    expect(input).toBeDisabled();
    fireEvent.click(screen.getByRole("button", { name: "Retry reply" }));
    expect(await screen.findByText(resolved.reply!)).toBeInTheDocument();
    await waitFor(() => expect(input).toHaveValue(""));
    expect(retryDelivery).toHaveBeenCalledExactlyOnceWith("retained-command");
    expect(send).toHaveBeenCalledTimes(1);
    expect(input).toBeEnabled();
  });
});
