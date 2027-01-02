import { cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { blank } from "../../app/useWorkEditor";
import { WorksContext } from "../../app/useWorks";
import type { SessionSummary } from "../../types";
import { OpenFileContext } from "../code/openFile";
import { UserMessage } from "./Messages";

afterEach(cleanup);

const works = [{ ...blank("写作"), id: "w1", icon: "pen", color: "violet", description: "起草文字", blocks: ["web"] }];
const sessions = [{ session_id: "aaaaaa111111", user_goal: "修登录" }] as SessionSummary[];
const preset = '[preset "写作": the user calls on it for this message.]';
const other = '[conversation "修登录": another one of the user\'s in this project.]';

function show(text: string) {
  const act = { edit: vi.fn(), openSession: vi.fn().mockResolvedValue(undefined), openFile: vi.fn() };
  const inside = { find: () => undefined, save: vi.fn(), mentions: { works, sessions, current: "wright" }, ...act };
  const { container } = render(<WorksContext value={inside}><OpenFileContext value={act.openFile}>
    <UserMessage text={text} /></OpenFileContext></WorksContext>);
  const chips = [...container.querySelectorAll<HTMLElement>(".mention-chip")];
  return { act, chips, names: chips.map((chip) => `${chip.dataset.kind}:${chip.textContent}`),
    body: container.querySelector(".msg-body")?.textContent };
}

it("shows what a message names as chips, without the brackets and the id", () => {
  const { names, body } = show(`让@[写作] 照 @[修登录 #aaaaaa] 改 @[src/a b.ts]，问 me@x.com\n\n${preset}\n${other}`);
  expect(names).toEqual(["preset:写作", "conversation:修登录", "file:a b.ts"]);
  expect(body).toBe("让写作 照 修登录 改 a b.ts，问 me@x.com");
});

it("marks a preset typed without brackets only when the agent was told of it", () => {
  expect(show(`让 @写作 改短\n\n${preset}`).names).toEqual(["preset:写作"]);
  expect(show("让 @写作 改短").names).toEqual([]);
});

it("knows a preset before its turn has started, and then has nothing to say about it", () => {
  const { chips, names } = show("@[写作] 改短");
  expect(names).toEqual(["preset:写作"]);
  fireEvent.click(chips[0]);
  expect(screen.queryByText("What the agent was told")).toBeNull();
});

it("says what the agent was told, and leads to the preset", () => {
  const { act, chips } = show(`@[写作] 改短\n\n${preset}`);
  expect(chips[0].dataset.color).toBe("violet");
  fireEvent.click(chips[0]);
  const details = within(screen.getByRole("dialog", { name: "写作" }));
  expect(details.getByText(preset.slice(1, -1))).toBeTruthy();
  expect(details.getByText("Web and search")).toBeTruthy();
  fireEvent.click(details.getByRole("button", { name: "Edit preset" }));
  expect(act.edit).toHaveBeenCalledWith("w1");
  expect(screen.queryByRole("dialog")).toBeNull();
});

it("leads to another conversation from its details, and to a file at once", () => {
  const { act, chips } = show(`看 @[修登录 #aaaaaa] 和 @[src/a.ts]\n\n${other}`);
  fireEvent.click(chips[0]);
  fireEvent.click(screen.getByRole("button", { name: "Open conversation" }));
  expect(act.openSession).toHaveBeenCalledWith("aaaaaa111111");
  fireEvent.click(chips[1]);
  expect(act.openFile).toHaveBeenCalledWith("src/a.ts");
});
