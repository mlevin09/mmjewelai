import {
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
} from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import {
  StudioClarificationRound,
  type ClarificationView,
} from "./StudioClarificationRound";

const view: ClarificationView = {
  revision: "r1",
  saved: [{ field: "jewelry_type", label: "Type", value: "Earrings" }],
  question: {
    id: "q1",
    text: "Which detail?",
    canSkip: true,
    options: [{ id: "v1", label: "Choice A" }],
  },
};

afterEach(cleanup);

describe("one Studio clarification round", () => {
  it("groups the only submit action with the message composer", async () => {
    const submit = vi.fn(async () => {});
    render(
      <StudioClarificationRound
        view={{ ...view, question: undefined }}
        locale="en"
        onSubmit={submit}
      />,
    );
    const composer = screen.getByRole("group", { name: "Message composer" });
    const input = screen.getByRole("textbox", { name: "Message" });
    const send = screen.getByRole("button", { name: "Send" });
    expect(composer).toContainElement(input);
    expect(composer).toContainElement(send);
    expect(send).toBeDisabled();
    fireEvent.change(input, { target: { value: "Add another detail" } });
    fireEvent.click(send);
    await waitFor(() => expect(submit).toHaveBeenCalledTimes(1));
    expect(input).toHaveValue("");
  });

  it("does not send or display a drafted choice as saved; sends both inputs once", async () => {
    const submit = vi.fn(async () => {});
    render(
      <StudioClarificationRound view={view} locale="en" onSubmit={submit} />,
    );
    const list = screen.getByRole("combobox");
    expect(list).toHaveValue("");
    fireEvent.change(list, { target: { value: "v1" } });
    fireEvent.change(screen.getByRole("textbox"), {
      target: { value: "Different answer" },
    });
    expect(submit).not.toHaveBeenCalled();
    expect(screen.getAllByRole("definition")).toHaveLength(1);
    fireEvent.click(screen.getByRole("button", { name: "Send" }));
    await waitFor(() => expect(list).toHaveValue(""));
    expect(submit).toHaveBeenCalledExactlyOnceWith({
      revision: "r1",
      questionId: "q1",
      action: "send",
      text: "Different answer",
      optionId: "v1",
    });
  });

  it("uses only new server choices and leaves the same composer open after Skip", async () => {
    const submit = vi.fn(async () => {});
    const { rerender } = render(
      <StudioClarificationRound view={view} locale="en" onSubmit={submit} />,
    );
    const composer = screen.getByRole("textbox");
    fireEvent.change(screen.getByRole("combobox"), { target: { value: "v1" } });
    const newQuestion = {
      id: "q2",
      text: "Different detail?",
      canSkip: true,
      options: [{ id: "v1", label: "Choice B" }],
    };
    rerender(
      <StudioClarificationRound
        view={{ ...view, question: newQuestion }}
        locale="en"
        onSubmit={submit}
      />,
    );
    expect(screen.getByRole("combobox")).toHaveValue("");
    fireEvent.click(screen.getByRole("button", { name: "Skip" }));
    expect(submit).toHaveBeenCalledExactlyOnceWith({
      revision: "r1",
      questionId: "q2",
      action: "skip",
      text: "",
      optionId: undefined,
    });
    rerender(
      <StudioClarificationRound
        view={{ ...view, question: undefined, reply: "Unchanged." }}
        locale="en"
        onSubmit={submit}
      />,
    );
    expect(screen.queryByRole("combobox")).not.toBeInTheDocument();
    await waitFor(() => expect(composer).toBeEnabled());
    expect(screen.getByRole("textbox")).toBe(composer);
  });

  it("shows one actionable question on a retained conflict, with the original choices", async () => {
    const submit = vi.fn(async () => {});
    render(
      <StudioClarificationRound
        view={{
          ...view,
          outcome: "CLARIFY",
          reply: "Which value do you mean?",
        }}
        locale="en"
        onSubmit={submit}
      />,
    );
    expect(
      screen.getByRole("group", { name: "Which value do you mean?" }),
    ).toBeInTheDocument();
    expect(screen.queryByText("Which detail?")).not.toBeInTheDocument();
    expect(screen.getAllByText("Which value do you mean?")).toHaveLength(1);
    expect(screen.getAllByRole("definition")).toHaveLength(1);

    fireEvent.change(screen.getByRole("combobox"), { target: { value: "v1" } });
    fireEvent.click(screen.getByRole("button", { name: "Send" }));
    await waitFor(() => expect(screen.getByRole("combobox")).toHaveValue(""));
    expect(submit).toHaveBeenCalledExactlyOnceWith({
      revision: "r1",
      questionId: "q1",
      action: "send",
      text: "",
      optionId: "v1",
    });
  });

  it("retains a failed local draft and does not claim a value was saved", async () => {
    const submit = vi.fn(async () => {
      throw new Error("unverified");
    });
    render(
      <StudioClarificationRound view={view} locale="ru" onSubmit={submit} />,
    );
    fireEvent.change(screen.getByRole("textbox"), {
      target: { value: "Не знаю" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Отправить" }));
    expect(await screen.findByRole("alert")).toBeInTheDocument();
    expect(screen.getByRole("textbox")).toHaveValue("Не знаю");
    expect(screen.getAllByRole("definition")).toHaveLength(1);
  });
});
