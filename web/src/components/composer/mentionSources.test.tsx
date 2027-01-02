import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { useState } from "react";
import { afterEach, expect, it, vi } from "vitest";
import { api } from "../../api";
import { WorksContext } from "../../app/useWorks";
import { blank } from "../../app/useWorkEditor";
import type { SessionSummary } from "../../types";
import { Composer } from "./Composer";
import { emptyDraft } from "./draft";
import { namedParts } from "./mentionSources";

afterEach(() => { cleanup(); vi.restoreAllMocks(); });

const works = ["写作", "审查"].map((name, index) => ({ ...blank(name), id: `w${index}`, description: `${name}用` }));
const sessions = [
  { session_id: "aaaaaa111111", project_id: "p", user_goal: "修 [登录] 按钮", status: "closed" },
  { session_id: "bbbbbb222222", project_id: "p", user_goal: "这一个", status: "open", work: "w1" },
  { session_id: "cccccc333333", project_id: "other", user_goal: "别的项目", status: "closed" },
] as SessionSummary[];

function Box({ sessionId = "bbbbbb222222" }: { sessionId?: string }) {
  const [draft, setDraft] = useState(emptyDraft());
  return <WorksContext value={{ find: () => undefined, save: vi.fn(), mentions: { works, sessions, current: "wright" } }}>
    <Composer sessionId={sessionId} projectId="p" connection="connected" draft={draft} running={false}
      updateDraft={(_, edit) => setDraft(edit)} submit={vi.fn()} cancel={vi.fn()} /></WorksContext>;
}
const type = (value: string) => {
  const box = screen.getByRole<HTMLTextAreaElement>("textbox", { name: "Message Wright" });
  fireEvent.change(box, { target: { value, selectionStart: value.length } });
  return box;
};
const found = () => screen.getAllByRole("option").map((row) => row.getAttribute("aria-label"));

it("offers presets, other conversations of the project and files, and puts the one picked into the sentence", async () => {
  vi.spyOn(api, "references").mockResolvedValue({ results: [{ path: "README.md", name: "README.md" }] });
  render(<Box />);
  const box = type("让@");
  await waitFor(() => expect(found()).toEqual(["写作", "修 [登录] 按钮", "README.md"]));
  for (const name of ["Presets", "Conversations", "Files"]) expect(screen.getByText(name)).toBeTruthy();
  fireEvent.keyDown(box, { key: "Enter" });
  expect(box.value).toBe("让@[写作] ");
  type("照 @登录");
  await waitFor(() => expect(found()).toContain("修 [登录] 按钮"));
  fireEvent.mouseDown(screen.getByRole("option", { name: "修 [登录] 按钮" }));
  expect(box.value).toBe("照 @[修 登录 按钮 #aaaaaa] ");
});

it("offers only files beside a conversation", async () => {
  vi.spyOn(api, "references").mockResolvedValue({ results: [{ path: "README.md", name: "README.md" }] });
  render(<Box sessionId="bbbbbb222222-side-12345678" />);
  type("@");
  await waitFor(() => expect(found()).toEqual(["README.md"]));
  expect(screen.queryByText("Files")).toBeNull();
});

it("shows what a sent message names without the brackets and the id", () => {
  expect(namedParts("让@[写作] 照 @[修登录 #aaaaaa] 改 @[src/a b.ts]，问 me@x.com").filter(({ named }) => named).map(({ text }) => text))
    .toEqual(["@写作", "@修登录", "@src/a b.ts"]);
});
