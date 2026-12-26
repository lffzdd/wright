import { act, cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { api } from "../../api";
import { setLocale } from "../../i18n";
import { AddWorkspaceDialog } from "../session/AddWorkspaceDialog";
import { confirmDialog, DialogHost } from "./dialogs";
import { InlineRename } from "./InlineRename";
import { MenuButton } from "./Menu";
import { canAutoFocusCard, isEditableTarget, isImeComposing, useRestoreFocus } from "./keyboard";

beforeEach(() => setLocale("en"));
afterEach(() => { cleanup(); vi.restoreAllMocks(); });

describe("keyboard & IME helpers", () => {
  it("detects IME composition across native isComposing and WebKit keyCode 229", () => {
    expect(isImeComposing({ isComposing: true })).toBe(true);
    expect(isImeComposing({ nativeEvent: { isComposing: true } })).toBe(true);
    expect(isImeComposing({ keyCode: 229 })).toBe(true);
    expect(isImeComposing({ isComposing: false, keyCode: 13 })).toBe(false);
  });

  it("recognizes editable controls and live terminals", () => {
    const shell = document.createElement("div");
    shell.className = "shell-view";
    const inner = document.createElement("div");
    shell.appendChild(inner);
    document.body.appendChild(shell);
    expect(isEditableTarget(inner)).toBe(true);
    shell.focus();
    const input = document.createElement("input");
    document.body.appendChild(input);
    input.focus();
    expect(canAutoFocusCard()).toBe(false);
    input.blur();
    expect(canAutoFocusCard()).toBe(true);
    shell.remove();
    input.remove();
  });
});

describe("SmallDialog safety & focus", () => {
  it("focuses Cancel by default on danger confirms instead of the destructive button", async () => {
    render(<DialogHost />);
    let result: Promise<boolean> = Promise.resolve(true);
    act(() => { result = confirmDialog({ title: "Discard changes?", danger: true }); });
    const cancel = screen.getByRole("button", { name: "Cancel" });
    expect(document.activeElement).toBe(cancel);
    fireEvent.click(cancel);
    await expect(result).resolves.toBe(false);
  });
});

describe("InlineRename IME protection", () => {
  it("does not commit on Enter during active IME composition", () => {
    const onSubmit = vi.fn();
    const onCancel = vi.fn();
    render(<InlineRename value="Old" label="Title" onSubmit={onSubmit} onCancel={onCancel} />);
    const input = screen.getByRole("textbox", { name: "Title" });
    fireEvent.change(input, { target: { value: "New" } });
    fireEvent.compositionStart(input);
    fireEvent.keyDown(input, { key: "Enter" });
    expect(onSubmit).not.toHaveBeenCalled();
    fireEvent.compositionEnd(input);
    fireEvent.keyDown(input, { key: "Enter" });
    expect(onSubmit).toHaveBeenCalledWith("New");
  });
});

describe("MenuPopover scroll resilience", () => {
  it("stays open when an unrelated scroll container scrolls (e.g. streaming timeline)", () => {
    const { container } = render(<div>
      <div className="conversation-scroll" data-testid="timeline" />
      <MenuButton label="Actions" items={[{ label: "Item A", onSelect: vi.fn() }]}>Open</MenuButton>
    </div>);
    fireEvent.click(screen.getByRole("button", { name: "Actions" }));
    expect(screen.getByRole("menu")).toBeTruthy();
    fireEvent.scroll(container.querySelector(".conversation-scroll")!);
    expect(screen.getByRole("menu")).toBeTruthy();
  });
});

describe("AddWorkspaceDialog typed path", () => {
  it("registers the path typed into the input directly when clicking Add", async () => {
    vi.spyOn(api, "folders").mockResolvedValue({
      path: "/home/me", parent: "/home", home: "/home/me", git: false, entries: [], truncated: false,
    });
    const register = vi.fn().mockResolvedValue(undefined);
    const close = vi.fn();
    render(<AddWorkspaceDialog close={close} register={register} />);
    const input = await screen.findByRole("textbox");
    await waitFor(() => expect((input as HTMLInputElement).value).toBe("/home/me"));
    fireEvent.change(input, { target: { value: "/custom/typed/repo" } });
    fireEvent.click(screen.getByRole("button", { name: "Add this folder" }));
    await waitFor(() => expect(register).toHaveBeenCalledWith("/custom/typed/repo"));
  });
});

describe("useRestoreFocus", () => {
  it("restores focus to the opener even when the modal renders an autoFocus input", () => {
    function Modal() {
      useRestoreFocus();
      return <div role="dialog"><input autoFocus aria-label="Search" /></div>;
    }
    const opener = document.createElement("button");
    document.body.appendChild(opener);
    opener.focus();
    const { unmount } = render(<Modal />);
    expect(document.activeElement).toBe(screen.getByRole("textbox", { name: "Search" }));
    unmount();
    expect(document.activeElement).toBe(opener);
    opener.remove();
  });
});
