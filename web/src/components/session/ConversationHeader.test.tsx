import { cleanup, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it } from "vitest";
import type { ViewState } from "../../types";
import { ConversationHeader } from "./ConversationHeader";

const view = (phase: string) => ({
  session: { session_id: "s", active: true, status: "running" }, plan: {}, pending_interactions: [], usage: {},
  connection: "connected",
  timeline: [{ id: "t1", kind: "shell", name: "shell", phase, arguments: { command: "sleep 5" } }],
} as unknown as ViewState);

function header(state: ViewState, terminalOpen: boolean) {
  render(<ConversationHeader state={state} title="t" projectName="p" railToggle={null} branchChip={null}
    onBeginRename={() => undefined} onRename={() => undefined}
    terminalOpen={terminalOpen} toggleTerminal={() => undefined} />);
  return screen.getByRole("button", { name: /^Terminal/ });
}

afterEach(cleanup);

describe("ConversationHeader terminal button", () => {
  it("shows a dot while the agent runs a command and the terminal is hidden", () => {
    const button = header(view("running"), false);
    expect(button.classList.contains("busy")).toBe(true);
    expect(button.getAttribute("aria-label")).toBe("Terminal (a command is running)");
  });

  it("drops the dot when the terminal is open or nothing is running", () => {
    expect(header(view("running"), true).classList.contains("busy")).toBe(false);
    cleanup();
    expect(header(view("succeeded"), false).classList.contains("busy")).toBe(false);
  });
});
