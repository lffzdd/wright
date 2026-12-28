import { act, cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { api } from "../../api";
import { setLocale } from "../../i18n";
import { AddWorkspaceDialog } from "../session/AddWorkspaceDialog";
import { SessionRail } from "../session/SessionRail";
import { confirmDialog, DialogHost, promptDialog } from "./dialogs";
import { MenuButton } from "./Menu";
import { Select } from "./Select";
import { SegmentedControl } from "./SegmentedControl";

beforeEach(() => setLocale("en"));
afterEach(() => { cleanup(); vi.restoreAllMocks(); });

describe("in-app dialogs", () => {
  it("resolves a confirm from the app dialog instead of the browser", async () => {
    const native = vi.spyOn(window, "confirm");
    render(<DialogHost />);
    let answer: Promise<boolean> = Promise.resolve(false);
    act(() => { answer = confirmDialog({ title: "Delete it?", message: "Gone for good.", danger: true }); });
    expect(screen.getByRole("alertdialog", { name: "Delete it?" })).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Confirm" }));
    await expect(answer).resolves.toBe(true);
    expect(native).not.toHaveBeenCalled();
    expect(screen.queryByRole("alertdialog")).toBeNull();
  });

  it("treats Escape as cancel and returns typed text from a prompt", async () => {
    render(<DialogHost />);
    let confirmed: Promise<boolean> = Promise.resolve(true);
    act(() => { confirmed = confirmDialog({ title: "Sure?" }); });
    fireEvent.keyDown(screen.getByRole("alertdialog"), { key: "Escape" });
    await expect(confirmed).resolves.toBe(false);

    let typed: Promise<string | null> = Promise.resolve(null);
    act(() => { typed = promptDialog({ title: "Name", initial: "old" }); });
    fireEvent.change(screen.getByRole("textbox", { name: "Name" }), { target: { value: "new" } });
    fireEvent.submit(screen.getByRole("textbox", { name: "Name" }));
    await expect(typed).resolves.toBe("new");
  });
});

describe("dialog checkbox", () => {
  it("starts checked and reports a change", () => {
    const seen: boolean[] = [];
    render(<DialogHost />);
    const check = { label: "Restore", initial: true, onChange: (value: boolean) => { seen.push(value); } };
    act(() => { void confirmDialog({ title: "Again?", check }); });
    const box = screen.getByRole<HTMLInputElement>("checkbox", { name: "Restore" });
    expect(box.checked).toBe(true);
    fireEvent.click(box);
    expect(seen).toEqual([false]);
  });
});

describe("MenuButton", () => {
  it("opens, runs an item, and closes on Escape", () => {
    const onSelect = vi.fn();
    render(<MenuButton label="More" items={[{ label: "Rename", onSelect }, "separator", { label: "Delete", danger: true, onSelect: vi.fn() }]}>…</MenuButton>);
    const trigger = screen.getByRole("button", { name: "More" });
    fireEvent.click(trigger);
    expect(trigger.getAttribute("aria-expanded")).toBe("true");
    fireEvent.keyDown(screen.getByRole("menu"), { key: "Escape" });
    expect(screen.queryByRole("menu")).toBeNull();
    fireEvent.click(trigger);
    fireEvent.click(screen.getByRole("menuitem", { name: "Rename" }));
    expect(onSelect).toHaveBeenCalledOnce();
    expect(screen.queryByRole("menu")).toBeNull();
  });
});

describe("SegmentedControl", () => {
  it("uses the shared .seg skin and selects by aria-checked", () => {
    const onChange = vi.fn();
    render(<SegmentedControl ariaLabel="Scope" value="session" onChange={onChange}
      options={[{ value: "git", label: "Uncommitted" }, { value: "session", label: "This session" }]} />);
    const group = screen.getByRole("radiogroup", { name: "Scope" });
    expect(group.classList.contains("seg")).toBe(true);
    const session = screen.getByRole("radio", { name: "This session" });
    const git = screen.getByRole("radio", { name: "Uncommitted" });
    expect(session.getAttribute("aria-checked")).toBe("true");
    expect(git.getAttribute("aria-checked")).toBe("false");
    expect(session.classList.contains("active")).toBe(false);
    fireEvent.click(git);
    expect(onChange).toHaveBeenCalledWith("git");
    fireEvent.click(session);
    expect(onChange).not.toHaveBeenCalledTimes(2);
  });
});

describe("Select", () => {
  it("keeps the suffix apart from the name, so only the name is shortened", () => {
    render(<Select ariaLabel="Model" value="a" valueLabel="A very long model name" valueSuffix="High" onChange={() => undefined} />);
    const trigger = screen.getByRole("button", { name: "Model" });
    expect(trigger.querySelector(".select-value")?.textContent).toBe("A very long model name");
    expect(trigger.querySelector(".select-suffix")?.textContent).toBe("High");
  });

  const options = [{ value: "a", label: "Alpha" }, { value: "b", label: "Beta", hint: "Second choice" }, { value: "c", label: "Gamma" }];

  it("shows the current label and picks from an in-app menu", () => {
    const onChange = vi.fn();
    render(<Select ariaLabel="Letter" value="a" options={options} onChange={onChange} />);
    const trigger = screen.getByRole("button", { name: "Letter" });
    expect(trigger.textContent).toBe("Alpha");
    fireEvent.click(trigger);
    expect(trigger.getAttribute("aria-expanded")).toBe("true");
    expect(screen.getByRole("menuitemradio", { name: "Alpha" }).getAttribute("aria-checked")).toBe("true");
    expect(document.activeElement).toBe(screen.getByRole("menuitemradio", { name: "Alpha" }));
    expect(screen.getByText("Second choice")).toBeTruthy();
    fireEvent.click(screen.getByRole("menuitemradio", { name: /Beta/ }));
    expect(onChange).toHaveBeenCalledWith("b");
    expect(screen.queryByRole("menu")).toBeNull();
    expect(document.activeElement).toBe(trigger);
  });

  it("opens with arrow keys, closes on Escape, and ignores re-picking the current value", () => {
    const onChange = vi.fn();
    render(<Select ariaLabel="Letter" value="c" options={options} onChange={onChange} />);
    const trigger = screen.getByRole("button", { name: "Letter" });
    fireEvent.keyDown(trigger, { key: "ArrowDown" });
    expect(document.activeElement).toBe(screen.getByRole("menuitemradio", { name: "Gamma" }));
    fireEvent.keyDown(screen.getByRole("menu"), { key: "Escape" });
    expect(screen.queryByRole("menu")).toBeNull();
    fireEvent.click(trigger);
    fireEvent.click(screen.getByRole("menuitemradio", { name: "Gamma" }));
    expect(onChange).not.toHaveBeenCalled();
  });

  it("stays closed when disabled", () => {
    render(<Select ariaLabel="Letter" value="a" options={options} onChange={() => undefined} disabled />);
    fireEvent.click(screen.getByRole("button", { name: "Letter" }));
    expect(screen.queryByRole("menu")).toBeNull();
  });

  it("closes when the open trigger is clicked again or an ancestor scrolls", () => {
    render(<div className="scroller">
      <Select ariaLabel="Letter" value="a" options={options} onChange={() => undefined} />
    </div>);
    const trigger = screen.getByRole("button", { name: "Letter" });
    fireEvent.click(trigger);
    expect(screen.getByRole("menu")).toBeTruthy();

    fireEvent.pointerDown(trigger);
    fireEvent.click(trigger);
    expect(screen.queryByRole("menu")).toBeNull();

    fireEvent.click(trigger);
    const menu = screen.getByRole("menu");
    fireEvent.scroll(menu);
    expect(screen.getByRole("menu")).toBeTruthy();

    fireEvent.scroll(trigger.parentElement as HTMLElement);
    expect(screen.queryByRole("menu")).toBeNull();
  });

  it("aligns to the trigger end and matches trigger width when requested", () => {
    const rect = (left: number, top: number, width: number, height: number) => ({
      left, right: left + width, top, bottom: top + height, width, height, x: left, y: top, toJSON: () => ({}),
    });
    vi.spyOn(HTMLElement.prototype, "getBoundingClientRect").mockImplementation(function (this: HTMLElement) {
      return this.getAttribute("role") === "menu" ? rect(0, 0, 240, 120) : rect(400, 100, 200, 32);
    });
    render(<Select ariaLabel="Letter" value="a" options={options} align="end" matchWidth onChange={() => undefined} />);
    fireEvent.click(screen.getByRole("button", { name: "Letter" }));
    const menu = screen.getByRole("menu");
    expect(menu.style.minWidth).toBe("200px");
    expect(menu.style.left).toBe("360px");
  });
});

describe("SessionRail rows", () => {
  const sessions = [{ session_id: "5a3312aa9f", user_goal: "Fix login", project_id: "one", active: true, status: "idle", agent_status: "completed" }];

  it("shows titles without session IDs and offers a right-click menu", () => {
    const onRenameStart = vi.fn();
    render(<SessionRail sessions={sessions} selected={null} onSelect={vi.fn()} onCreate={vi.fn()} open workspaces={[{ project_id: "one", name: "One", selected: true }]} onRenameStart={onRenameStart} onArchive={vi.fn()} />);
    expect(screen.queryByText(/#5a3312/)).toBeNull();
    expect(screen.queryByText("Completed")).toBeNull();
    fireEvent.contextMenu(screen.getByRole("button", { name: /Fix login/ }));
    fireEvent.click(screen.getByRole("menuitem", { name: "Rename" }));
    expect(onRenameStart).toHaveBeenCalledWith(sessions[0]);
  });

  it("renames in place and adds projects from the project menu", () => {
    const onRenameSubmit = vi.fn();
    const onRegisterWorkspace = vi.fn();
    render(<SessionRail sessions={sessions} selected={null} onSelect={vi.fn()} onCreate={vi.fn()} open workspaces={[{ project_id: "one", name: "One", selected: true }]} renaming="5a3312aa9f" onRenameSubmit={onRenameSubmit} onRegisterWorkspace={onRegisterWorkspace} />);
    const input = screen.getByRole("textbox", { name: "Session title" });
    fireEvent.change(input, { target: { value: "Fix OAuth login" } });
    fireEvent.keyDown(input, { key: "Enter" });
    expect(onRenameSubmit).toHaveBeenCalledWith(sessions[0], "Fix OAuth login");
    fireEvent.click(screen.getByRole("button", { name: "Switch project: One" }));
    fireEvent.click(screen.getByRole("menuitem", { name: "Add project…" }));
    expect(onRegisterWorkspace).toHaveBeenCalledOnce();
  });
});

describe("AddWorkspaceDialog", () => {
  it("browses folders and registers the current one", async () => {
    const folders = vi.spyOn(api, "folders").mockImplementation(async (path?: string) => path === "/home/me/code"
      ? { path: "/home/me/code", parent: "/home/me", home: "/home/me", git: true, entries: [], truncated: false }
      : { path: "/home/me", parent: "/home", home: "/home/me", git: false, entries: [{ name: "code", path: "/home/me/code", git: true }], truncated: false });
    const register = vi.fn().mockResolvedValue(undefined);
    const close = vi.fn();
    render(<AddWorkspaceDialog close={close} register={register} />);
    fireEvent.click(await screen.findByRole("button", { name: /code/ }));
    await waitFor(() => expect(folders).toHaveBeenCalledWith("/home/me/code"));
    await screen.findByText("No subfolders");
    fireEvent.click(screen.getByRole("button", { name: "Add this folder" }));
    await waitFor(() => expect(register).toHaveBeenCalledWith("/home/me/code"));
    await waitFor(() => expect(close).toHaveBeenCalled());
  });
});
