import { act, cleanup, render, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { ShellView } from "./ShellView";

const term = vi.hoisted(() => ({
  type: undefined as unknown as (data: string) => void, focused: 0, options: {} as Record<string, unknown>,
}));
vi.mock("@xterm/xterm", () => ({
  Terminal: class {
    cols = 80;
    rows = 24;
    options: Record<string, unknown>;
    constructor(options: Record<string, unknown>) { this.options = options; term.options = options; }
    loadAddon() { /* Nothing to draw. */ }
    open() { /* Nothing to draw. */ }
    write() { /* Nothing to draw. */ }
    dispose() { /* Nothing is held. */ }
    focus() { term.focused += 1; }
    onData(listener: (data: string) => void) { term.type = listener; return { dispose: () => undefined }; }
  },
}));
vi.mock("@xterm/addon-fit", () => ({ FitAddon: class { fit() { /* Keeps its size. */ } } }));
vi.mock("@xterm/addon-webgl", () => ({ WebglAddon: class { onContextLoss() { /* Never lost. */ } } }));

const socket = { readyState: 0, sent: [] as string[], onopen: () => undefined as void };
beforeEach(() => {
  term.focused = 0;
  vi.stubGlobal("ResizeObserver", class { observe() { /* Fired by nobody. */ } disconnect() { /* Nothing is held. */ } });
  Object.assign(socket, { readyState: 0, sent: [], onopen: () => undefined });
  vi.stubGlobal("WebSocket", Object.assign(function WebSocket() {
    return Object.assign(socket, { send: (text: string) => socket.sent.push(text), close: () => undefined });
  }, { OPEN: 1 }));
});
afterEach(() => { cleanup(); vi.unstubAllGlobals(); });

const shell = {
  terminal_id: "t", title: "zsh", shell: "zsh", cwd: "/p", created_at: 1, running: true, busy: false, exit_code: null,
};

it("follows the code font and size while it is open", async () => {
  Object.assign(document, { fonts: { load: () => Promise.resolve([]) } });
  const { style } = document.documentElement;
  render(<ShellView shell={shell} active onEnded={() => undefined} />);
  await waitFor(() => expect(term.options.fontSize).toBe(13));
  style.setProperty("--font-mono", '"Menlo", monospace');
  style.setProperty("--code-size", "16px");
  await waitFor(() => expect(term.options.fontSize).toBe(16));
  expect(term.options.fontFamily).toMatch(/^"Menlo", monospace/);
  style.removeProperty("--font-mono");
  style.removeProperty("--code-size");
});

it("keeps what is typed before the connection is open", async () => {
  render(<ShellView shell={shell} active onEnded={() => undefined} />);
  // It takes the cursor as soon as it is drawn, so typing can start at once.
  await waitFor(() => expect(term.focused).toBeGreaterThan(0));
  act(() => { term.type("l"); term.type("s\r"); });
  act(() => { socket.readyState = 1; socket.onopen(); });
  act(() => term.type("x"));
  const typed = socket.sent.map((text) => JSON.parse(text) as { type: string; data?: string })
    .filter((frame) => frame.type === "input").map((frame) => frame.data).join("");
  expect(typed).toBe("ls\rx");
});
