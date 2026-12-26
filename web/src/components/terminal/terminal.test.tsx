import { act, cleanup, fireEvent, render, renderHook, screen, waitFor, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { api } from "../../api";
import { useTerminalPanel } from "../../app/useTerminalPanel";
import type { ShellCall } from "../cards/ToolCard";
import { AgentCommands } from "./AgentCommands";
import { TerminalPanel } from "./TerminalPanel";
import { useShellsBusy } from "./useShellsBusy";
import type { UserShells } from "./useUserShells";

// xterm.js needs a real canvas; the panel's own behaviour is what these tests cover.
vi.mock("./ShellView", () => ({
  ShellView: ({ shell, active, input }: {
    shell: { title: string }; active: boolean; input?: { text: string } | null;
  }) => <div data-testid="shell-view" hidden={!active}>{shell.title}:{input?.text ?? ""}</div>,
}));

const call = (overrides: Partial<ShellCall>): ShellCall => ({
  callId: "c1", command: "npm test", phase: "succeeded", code: 0, output: "ok", durationMs: 1200, refused: false, backgroundId: null, ...overrides,
});

function shellsStub(overrides: Partial<UserShells> = {}): UserShells {
  return {
    available: true, reason: "", shells: [], error: "",
    open: vi.fn(async () => null), close: vi.fn(async () => undefined), rename: vi.fn(async () => undefined),
    ended: vi.fn(), setBusy: vi.fn(), ...overrides,
  };
}

function panelState(overrides: Partial<ReturnType<typeof useTerminalPanel>> = {}) {
  const { result } = renderHook(() => useTerminalPanel("bottom", false));
  return { ...result.current, ...overrides };
}

afterEach(() => { cleanup(); vi.unstubAllGlobals(); vi.restoreAllMocks(); vi.useRealTimers(); localStorage.clear(); });

describe("AgentCommands", () => {
  it("filters failed commands, expands output and offers the fix", () => {
    const onFix = vi.fn();
    const onRun = vi.fn();
    render(<AgentCommands onFix={onFix} onRun={onRun} calls={[
      call({}), call({ callId: "c2", command: "pytest", phase: "failed", code: 1, output: "1 failed" }),
    ]} />);

    expect(screen.getByRole("radio", { name: "All 2" })).toBeTruthy();
    fireEvent.click(screen.getByRole("radio", { name: "Failed 1" }));
    expect(screen.queryByText("npm test")).toBeNull();

    fireEvent.click(screen.getByRole("button", { name: /pytest/ }));
    expect(screen.getByText("1 failed")).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Ask agent to fix" }));
    expect(onFix).toHaveBeenCalledWith(expect.objectContaining({ command: "pytest", code: 1 }));
    fireEvent.click(screen.getByRole("button", { name: "Run in a shell" }));
    expect(onRun).toHaveBeenCalledWith("pytest");
  });

  it("does not offer to fix a command the person refused", () => {
    render(<AgentCommands onFix={vi.fn()} calls={[call({ phase: "failed", code: null, refused: true })]} />);
    expect(screen.getByText("Denied")).toBeTruthy();
    expect(screen.queryByRole("button", { name: "Ask agent to fix" })).toBeNull();
  });

  it("says when the agent has not run anything", () => {
    render(<AgentCommands calls={[]} />);
    expect(screen.getByText("Commands the agent runs appear here.")).toBeTruthy();
  });
});

describe("TerminalPanel", () => {
  it("opens a shell in a new tab and types a command into it", async () => {
    const shell = { terminal_id: "term-1", title: "zsh 1", shell: "zsh", cwd: "/p", created_at: 1, running: true, busy: false, exit_code: null };
    const shells = shellsStub();
    shells.open = vi.fn(async () => { shells.shells = [shell]; return shell; });
    const { rerender } = render(<TerminalPanel panel={panelState()} shells={shells} calls={[call({})]} />);

    fireEvent.click(screen.getByRole("button", { name: "Run in a shell" }));
    await waitFor(() => expect(shells.open).toHaveBeenCalled());
    rerender(<TerminalPanel panel={panelState()} shells={{ ...shells }} calls={[call({})]} />);

    const tab = await screen.findByRole("tab", { name: /zsh 1/ });
    expect(tab.getAttribute("aria-selected")).toBe("true");
    expect(screen.getByTestId("shell-view").textContent).toBe("zsh 1:npm test\r");
  });

  it("renames on double-click and closes a shell from its tab", async () => {
    const shell = { terminal_id: "term-1", title: "zsh 1", shell: "zsh", cwd: "/p", created_at: 1, running: true, busy: false, exit_code: null };
    const shells = shellsStub({ shells: [shell] });
    render(<TerminalPanel panel={panelState()} shells={shells} calls={[]} />);

    fireEvent.doubleClick(screen.getByRole("tab", { name: /zsh 1/ }));
    const field = screen.getByLabelText("Shell name");
    fireEvent.change(field, { target: { value: "server" } });
    fireEvent.keyDown(field, { key: "Enter" });
    expect(shells.rename).toHaveBeenCalledWith("term-1", "server");

    fireEvent.click(screen.getByRole("button", { name: "Close zsh 1" }));
    await waitFor(() => expect(shells.close).toHaveBeenCalledWith("term-1"));
  });

  it("pulses a shell's dot while a command runs in it", () => {
    const shell = {
      terminal_id: "term-1", title: "zsh 1", shell: "zsh", cwd: "/p", created_at: 1, running: true, busy: true, exit_code: null,
    };
    const shells = shellsStub({ shells: [shell] });
    const { container } = render(<TerminalPanel panel={panelState()} shells={shells} calls={[]} />);
    expect(screen.getByRole("tab", { name: /zsh 1.*a command is running/ })).toBeTruthy();
    expect(container.querySelector(".terminal-live.busy")).toBeTruthy();
  });

  it("explains why shells are missing and hides the new-shell button", () => {
    render(<TerminalPanel panel={panelState()} calls={[]}
      shells={shellsStub({ available: false, reason: "Interactive terminals need macOS or Linux." })} />);

    expect(screen.getByText(/Interactive terminals need macOS or Linux/)).toBeTruthy();
    expect(screen.queryByRole("button", { name: "New shell" })).toBeNull();
    expect(screen.queryByRole("button", { name: "Run in a shell" })).toBeNull();
  });

  it("wires the dock, maximize, collapse and close controls", () => {
    const panel = panelState({
      switchDock: vi.fn(), toggleMaximized: vi.fn(), toggleCollapsed: vi.fn(), close: vi.fn(),
    });
    render(<TerminalPanel panel={panel} shells={shellsStub()} calls={[]} />);
    const controls = within(screen.getByTestId("terminal"));

    fireEvent.click(controls.getByRole("button", { name: "Move into the inspector" }));
    fireEvent.click(controls.getByRole("button", { name: "Maximize terminal" }));
    fireEvent.click(controls.getByRole("button", { name: "Collapse terminal" }));
    fireEvent.click(controls.getByRole("button", { name: "Close" }));
    expect(panel.switchDock).toHaveBeenCalled();
    expect(panel.toggleMaximized).toHaveBeenCalled();
    expect(panel.toggleCollapsed).toHaveBeenCalled();
    expect(panel.close).toHaveBeenCalled();
  });
});

describe("useTerminalPanel", () => {
  it("follows the saved dock until the panel's button overrides it, and uses the bottom on narrow screens", () => {
    const { result, rerender } = renderHook(({ dock, compact }) => useTerminalPanel(dock, compact), {
      initialProps: { dock: "right" as "right" | "bottom", compact: false },
    });
    expect(result.current.placement).toBe("inspector");

    act(() => result.current.switchDock());
    expect(result.current.placement).toBe("bottom");

    rerender({ dock: "bottom", compact: false });
    expect(result.current.placement).toBe("bottom");
    rerender({ dock: "right", compact: false });
    expect(result.current.placement).toBe("inspector");
    rerender({ dock: "right", compact: true });
    expect(result.current.placement).toBe("bottom");
    expect(result.current.canDock).toBe(false);
  });

  const host = (showing = false) => ({ showing, show: vi.fn(), leave: vi.fn(), close: vi.fn() });

  it("shows the terminal where it moves to", () => {
    const side = host();
    const { result } = renderHook(() => useTerminalPanel("bottom", false, side));
    act(() => result.current.switchDock());
    expect(result.current.placement).toBe("inspector");
    expect(side.show).toHaveBeenCalledTimes(1);
    act(() => result.current.switchDock());
    expect([result.current.placement, result.current.open]).toEqual(["bottom", true]);
  });

  it("in the side panel goes to a terminal tab, and from there back to what was shown", () => {
    const away = host();
    const closed = renderHook(() => useTerminalPanel("right", false, away));
    act(() => closed.result.current.toggle());
    expect(away.show).toHaveBeenCalledTimes(1);
    const shown = host(true);
    const { result } = renderHook(() => useTerminalPanel("right", false, shown));
    expect(result.current.open).toBe(true);
    act(() => result.current.toggle());
    expect(shown.leave).toHaveBeenCalledTimes(1);
  });

  it("on narrow screens opens at the bottom and closes the side panel that would cover it", () => {
    const side = host();
    const { result } = renderHook(() => useTerminalPanel("right", true, side));
    act(() => result.current.toggle());
    expect(result.current.open).toBe(true);
    expect(side.close).toHaveBeenCalledTimes(1);
    expect(side.show).not.toHaveBeenCalled();
    // Asked for again from the side panel's menu it stays; only the shortcut closes it.
    act(() => result.current.show());
    expect(result.current.open).toBe(true);
    act(() => result.current.toggle());
    expect(result.current.open).toBe(false);
  });

  it("offers no dock button where the terminal can only sit at the bottom", () => {
    render(<TerminalPanel panel={panelState({ canDock: false, placement: "bottom" })} shells={shellsStub()} calls={[]} />);
    expect(within(screen.getByTestId("terminal")).queryByRole("button", { name: /Move into the inspector/ })).toBeNull();
  });

  it("remembers the size between visits", () => {
    const { result } = renderHook(() => useTerminalPanel("bottom", false));
    act(() => result.current.setHeight(333));
    const again = renderHook(() => useTerminalPanel("bottom", false));
    expect(again.result.current.height).toBe(333);
  });
});

describe("useShellsBusy", () => {
  const view = (busy: boolean[]) => ({
    available: true, reason: null,
    terminals: busy.map((value, index) => ({
      terminal_id: `term-${index}`, title: "zsh", shell: "zsh", cwd: "/p", created_at: 1, running: true,
      busy: value, exit_code: null,
    })),
  });

  it("polls while the project has shells and reports a running command", async () => {
    vi.useFakeTimers();
    const terminals = vi.spyOn(api, "terminals")
      .mockResolvedValueOnce(view([false, false])).mockResolvedValueOnce(view([false, true]));
    const { result } = renderHook(() => useShellsBusy("p", true));
    await act(async () => { await Promise.resolve(); });
    expect(result.current).toBe(false);
    await act(async () => { await vi.advanceTimersByTimeAsync(2000); });
    expect(result.current).toBe(true);
    expect(terminals).toHaveBeenCalledTimes(2);
  });

  it("stops when there are no shells and does not ask while the panel is open", async () => {
    vi.useFakeTimers();
    const terminals = vi.spyOn(api, "terminals").mockResolvedValue(view([]));
    renderHook(() => useShellsBusy("p", true));
    await act(async () => { await vi.advanceTimersByTimeAsync(6000); });
    expect(terminals).toHaveBeenCalledTimes(1);
    renderHook(() => useShellsBusy("p", false));
    expect(terminals).toHaveBeenCalledTimes(1);
  });
});
