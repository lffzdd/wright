import { cleanup, fireEvent, render } from "@testing-library/react";
import { afterEach, beforeEach, expect, it } from "vitest";
import { setLocale } from "../../i18n";
import type { TimelineItem } from "../../types";
import { toolCardFromTimeline } from "./ToolCard";
import { browserSubject } from "./BrowserOutput";

beforeEach(() => setLocale("en"));
afterEach(cleanup);

const image = { id: "art_1", media_type: "image/png", name: "screenshot.png", size: 9 };

function card(
  name: string, args: Record<string, unknown>, data: unknown, artifacts: unknown[] = [], live = true, unfold = true,
) {
  const item = {
    id: "1", kind: name === "shell" ? "shell" : "tool", name, call_id: "1", phase: "succeeded", arguments: args,
    result: { ok: true, err: "", data, artifacts },
  } as TimelineItem;
  const { container } = render(<>{toolCardFromTimeline(item, "s1", false, live)}</>);
  const head = container.querySelector(".tool-head") as HTMLElement;
  if (unfold && head.getAttribute("aria-expanded") !== "true") fireEvent.click(head);
  return container;
}

it("shows a screenshot right away and says when its file is gone", () => {
  const view = card("browser_screenshot", {}, { type: "image", url: "http://localhost:5173/", size: 9 }, [image], false, false);
  // Also in a finished turn: the person asked to see it.
  const picture = view.querySelector("img") as HTMLImageElement;
  expect(picture.getAttribute("src")).toBe("/api/v1/sessions/s1/artifacts/art_1");
  fireEvent.error(picture);
  expect(view.querySelector("img")).toBeNull();
  expect(view.textContent).toContain("screenshot.png is no longer available.");
});

it("shows a picture that was read with its size, and not the record of it", () => {
  const data = { type: "image", media_type: "image/png", width: 2000, height: 1136, size: 194912 };
  const view = card("read", { file: "chart.png" }, data, [{ ...image, name: "chart.png" }]);
  expect(view.querySelector(".tool-images img")).not.toBeNull();
  expect(view.querySelector(".tool-meta")?.textContent).toContain("2000×1136");
  expect(view.textContent).not.toContain("media_type");
});

it("keeps the cells of a notebook as they were read", () => {
  const content = '<cell number="1" id="a" type="code">\nx = 1\ny = 2\n</cell>';
  const view = card("read", { file: "a.ipynb" }, { type: "notebook", content });
  expect(view.querySelector("pre")?.textContent).toBe(content);
});

it("shows the address, problems, blocked addresses and text of a page instead of JSON", () => {
  const view = card("browser_open", { url: "http://localhost:5173/" }, {
    url: "http://localhost:5173/", title: "Shop", size: "390x844", page: "- heading Cart", problems: ["[error] boom"],
    blocked: ["fonts.example.com:443"],
  });
  expect(view.querySelector(".tool-arg")?.textContent).toContain("http://localhost:5173/");
  expect(view.querySelector(".browser-where a")?.getAttribute("href")).toBe("http://localhost:5173/");
  for (const text of ["Shop · 390x844", "- heading Cart", "[error] boom", "fonts.example.com:443"]) expect(view.textContent).toContain(text);
  expect(view.querySelector(".so-raw")).toBeNull();
});

it("does not link an address a page made up", () => {
  const view = card("browser_eval", { script: "1" }, { url: "javascript:alert(1)", value: "1" });
  expect(view.querySelector(".browser-where a")).toBeNull();
});

it("names the action in the head of a click", () => {
  expect(card("browser_act", { action: "click", ref: "e5" }, { page: "x" }).querySelector(".tool-arg")?.textContent).toContain("click e5");
});

it("names the element that was clicked, not its number on the page", () => {
  const item = {
    id: "1", kind: "tool", name: "browser_act", call_id: "1", phase: "succeeded", arguments: { action: "click", ref: "e5" },
    result: { ok: true, err: "", data: { page: "x" }, display: { subject: 'click button "Add"' } },
  } as unknown as TimelineItem;
  const { container } = render(<>{toolCardFromTimeline(item, "s1", false, true)}</>);
  expect(container.querySelector(".tool-arg")?.textContent).toBe('click button "Add"');
});

it.each(["shell_output", "shell_kill"])("says which command %s is about", (name) => {
  const view = card(name, { command_id: "cmd_1" }, { command_id: "cmd_1", description: "node\n server.js", output: "" });
  expect(view.querySelector(".tool-arg")?.textContent).toBe("node server.js");
});

it("links what a command serves and warns when the network can reach it", () => {
  const view = card("shell", { command: "npm run dev", ports: [5173] }, {
    command_id: "cmd_1", status: "running", serving: ["http://localhost:5173"], open_to_network: [5173],
  });
  expect(view.querySelector(".served-ports a")?.getAttribute("href")).toBe("http://localhost:5173");
  expect(view.querySelector(".served-exposed")?.textContent).toContain("5173");
});

it("names an inline script in the agent's words, with the command behind them", () => {
  const command = "python3 - <<'PY'\nimport sqlite3\nPY";
  const view = card("shell", { command, description: "Revenue by city" }, { returncode: 0, output: "1" });
  expect(view.querySelector(".tool-arg-note")?.textContent).toBe("Revenue by city");
  expect(view.querySelector(".tool-arg")?.getAttribute("title")).toBe(command);
  expect(view.querySelector(".term-cmd")?.textContent).toContain("import sqlite3");
});

it("starts at the end of a failed command's output, where the error is", () => {
  const failed = card("shell", { command: "python3 x.py" }, { returncode: 1, output: "rows\nTypeError: no" });
  expect(failed.querySelector(".from-end")?.textContent).toContain("TypeError: no");
  const passed = card("shell", { command: "python3 x.py" }, { returncode: 0, output: "rows" });
  expect(passed.querySelector(".from-end")).toBeNull();
});

it("says that something runs on after a command that ended", () => {
  const view = card("shell", { command: "npm start &" }, { command_id: "cmd_1", returncode: 0, left_running: true, output: "" });
  expect(view.querySelector(".denied-pill")?.textContent).toBe("Moved to background");
  const long = card("shell", { command: "npm run build" }, { command_id: "cmd_2", returncode: 0, truncated: true, output: "x" });
  expect(long.querySelector(".denied-pill")).toBeNull();
});

it("tells a look at the phone layout from one at the desktop", () => {
  const url = "http://localhost:4173";
  expect(browserSubject("browser_open", { url, width: 390, height: 844 })).toBe(`${url} · 390×844`);
  expect(browserSubject("browser_open", { url })).toBe(url);
});
