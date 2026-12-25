import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import type { ViewState } from "../../types";
import { ConversationHeader } from "./ConversationHeader";
import { ConversationMenu } from "./ConversationMenu";

afterEach(cleanup);

function pill(execution: string, agentStatus: string, asks: string[] = [], connection = "connected") {
  const state = {
    connection, pending_interactions: asks.map((kind) => ({ request_id: kind, kind })), timeline: [],
    session: { session_id: "s", status: execution, execution, agent_status: agentStatus },
  } as unknown as ViewState;
  render(<ConversationHeader state={state} title="Task" projectName="shop" railToggle={null} branchChip={null}
    onBeginRename={() => undefined} onRename={() => undefined} terminalToggle={null} />);
  return screen.queryByRole("status")?.className ?? "";
}

describe("the state in the top bar", () => {
  // The line above the message box already says what a running turn does.
  it.each(["failed", "interrupted", "cancelled", "completed", ""])("is silent while a turn runs after one that ended %s", (before) => {
    expect(pill("running", before)).toBe("");
  });

  it("says the connection is lost whatever the turn was doing", () => {
    expect(pill("running", "", [], "reconnecting")).toMatch(/ waiting$/);
    expect(screen.getByRole("status").textContent).toBe("Reconnecting");
  });

  it("still tells that the last turn failed", () => {
    expect(pill("idle", "failed")).toMatch(/ failed$/);
  });

  it.each([["ask_user", "Waiting for your answer"], ["permission", "Permission required"]])("names what a waiting %s wants", (kind, text) => {
    pill("waiting_input", "", [kind]);
    expect(screen.getByRole("status").textContent).toBe(text);
  });
});

describe("taking the conversation along", () => {
  const open = () => fireEvent.click(screen.getByRole("button", { name: "Copy or download the conversation" }));

  it("copies it as Markdown and says so", async () => {
    const writeText = vi.fn(() => Promise.resolve());
    vi.stubGlobal("navigator", { ...navigator, clipboard: { writeText } });
    render(<ConversationMenu title="Task" timeline={[{ kind: "text", role: "user", text: "hello" } as never]} />);
    open();
    fireEvent.click(screen.getByRole("menuitem", { name: "Copy conversation as Markdown" }));
    await waitFor(() => expect(screen.getByRole("button", { name: "Copied" })).toBeTruthy());
    expect(writeText).toHaveBeenCalledWith(expect.stringContaining("hello"));
    vi.unstubAllGlobals();
  });

  it("offers nothing to take from an empty one", () => {
    render(<ConversationMenu title="Task" timeline={[]} />);
    open();
    expect(screen.getAllByRole("menuitem").every((item) => (item as HTMLButtonElement).disabled)).toBe(true);
  });
});
