import { act, cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { useState } from "react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { api } from "../../api";
import { Composer } from "./Composer";
import type { Quote } from "../quote/quotes";
import { emptyDraft, type Draft } from "./draft";

afterEach(() => { cleanup(); vi.restoreAllMocks(); });

function mount(prompt = "Hello", more: Partial<Draft> = {}) {
  const submit = vi.fn<(...args: unknown[]) => Promise<"accepted">>(async () => "accepted");
  function Harness() {
    const [draft, setDraft] = useState<Draft>({ ...emptyDraft(), prompt, ...more });
    return <Composer sessionId="session-a" connection="connected" draft={draft}
      updateDraft={(_, patch) => setDraft(patch)} submit={submit} cancel={async () => undefined} running={false} />;
  }
  const rendered = render(<Harness />);
  return { ...rendered, submit, box: screen.getByRole("textbox", { name: "Message Wright" }) };
}

describe("composer input", () => {
  it.each([["medium", "Medium"], ["", "Default"]] as const)("names the effort of a model left at its own, %j", (standard, name) => {
    render(<Composer sessionId="session-a" connection="connected" draft={emptyDraft()} updateDraft={vi.fn()}
      submit={vi.fn(async () => "accepted" as const)} cancel={async () => undefined} running={false}
      currentModel="m" onModel={vi.fn()} onEffort={vi.fn()}
      effort={{ current: "default", levels: ["low", "medium"], standard }} />);
    expect(screen.getByRole("button", { name: /Model/ }).textContent).toBe(`m${name}`);
  });

  it("confirms Chinese IME composition without submitting, then submits on a separate Enter", async () => {
    const { box, submit } = mount("你好");
    fireEvent.compositionStart(box);
    fireEvent.keyDown(box, { key: "Enter", code: "Enter", isComposing: true });
    expect(submit).not.toHaveBeenCalled();
    fireEvent.compositionEnd(box);
    fireEvent.keyDown(box, { key: "Enter", code: "Enter" });
    await act(async () => undefined);
    expect(submit).toHaveBeenCalledTimes(1);
    expect(submit.mock.calls[0]?.[1]).toBe("你好");
  });

  it("does not select a mention when Enter is confirming an IME candidate", async () => {
    vi.spyOn(api, "search").mockResolvedValue({ kind: "file", results: [{ path: "example.txt" }] });
    const { box, submit } = mount("");
    fireEvent.change(box, { target: { value: "@文", selectionStart: 2 } });
    await screen.findByRole("option", { name: "example.txt" });
    fireEvent.keyDown(box, { key: "Enter", keyCode: 229 });
    expect(screen.getByRole("listbox")).toBeTruthy();
    expect((box as HTMLTextAreaElement).value).toBe("@文");
    expect(submit).not.toHaveBeenCalled();
  });

  it("sends a command typed in full with one Enter, and reads the list once", async () => {
    const commands = vi.spyOn(api, "commands").mockResolvedValue([
      { name: "/compact", description: "Shorten", usage: "" }, { name: "/compare", description: "Compare", usage: "" }]);
    vi.spyOn(api, "skillSwitches").mockResolvedValue({ skills: [] } as never);
    const { box, submit } = mount("");
    for (const value of ["/", "/comp", "/compact"]) {
      fireEvent.change(box, { target: { value, selectionStart: value.length } });
      await screen.findByRole("option", { name: /compact/ });
    }
    expect(commands).toHaveBeenCalledTimes(1);
    fireEvent.keyDown(box, { key: "Enter" });
    await act(async () => undefined);
    expect(submit.mock.calls.map((call) => call[1])).toEqual(["/compact"]);
    expect(screen.queryByRole("listbox")).toBeNull();
  });

  it("completes a command that is not typed out yet", async () => {
    vi.spyOn(api, "commands").mockResolvedValue([{ name: "/compact", description: "Shorten", usage: "" }]);
    vi.spyOn(api, "skillSwitches").mockResolvedValue({ skills: [] } as never);
    const { box, submit } = mount("");
    fireEvent.change(box, { target: { value: "/comp", selectionStart: 5 } });
    await screen.findByRole("option", { name: /compact/ });
    fireEvent.keyDown(box, { key: "Enter" });
    expect(submit).not.toHaveBeenCalled();
    expect(screen.getByRole("button", { name: /Remove .*compact/ })).toBeTruthy();
  });

  it("does not open the command list over the box after the command was sent", async () => {
    vi.spyOn(api, "commands").mockResolvedValue([{ name: "/compact", description: "Shorten", usage: "" }]);
    vi.spyOn(api, "skillSwitches").mockResolvedValue({ skills: [] } as never);
    const { box, submit } = mount("");
    fireEvent.change(box, { target: { value: "/compact", selectionStart: 8 } });
    fireEvent.submit(box.closest("form")!);
    await act(async () => undefined);
    expect(submit).toHaveBeenCalledTimes(1);
    expect(screen.queryByRole("listbox")).toBeNull();
  });

  it("shows a picture that waits to be sent as itself", async () => {
    vi.stubGlobal("URL", Object.assign(URL, { createObjectURL: () => "blob:shot", revokeObjectURL: () => undefined }));
    function Harness() {
      const [draft, setDraft] = useState<Draft>(emptyDraft());
      return <Composer sessionId="draft:p" connection="connected" draft={draft} deferUploads running={false}
        updateDraft={(_, patch) => setDraft(patch)} submit={async () => "accepted"} cancel={async () => undefined} />;
    }
    const { container } = render(<Harness />);
    const files = [new File(["x"], "shot.png", { type: "image/png" }), new File(["x"], "notes.md", { type: "text/markdown" })];
    fireEvent.change(container.querySelector('input[type="file"]')!, { target: { files } });
    await screen.findByText("shot.png");
    expect(Array.from(container.querySelectorAll(".chip img"), (image) => image.getAttribute("src"))).toEqual(["blob:shot"]);
    fireEvent.click(screen.getByRole("button", { name: /Remove shot\.png/ }));
    expect(container.querySelector(".chip img")).toBeNull();
    expect(screen.getByText("notes.md")).toBeDefined();
  });

  it("does not submit while an attachment is still uploading", async () => {
    let finish!: (value: Awaited<ReturnType<typeof api.uploadAttachment>>) => void;
    vi.spyOn(api, "uploadAttachment").mockReturnValue(new Promise((resolve) => { finish = resolve; }));
    const { container, box, submit } = mount();
    const input = container.querySelector('input[type="file"]')!;
    fireEvent.change(input, { target: { files: [new File(["image"], "example.png", { type: "image/png" })] } });
    fireEvent.submit(container.querySelector("form")!);
    fireEvent.keyDown(box, { key: "Enter" });
    expect(submit).not.toHaveBeenCalled();
    await act(async () => { finish({ id: "a", filename: "example.png" } as Awaited<ReturnType<typeof api.uploadAttachment>>); });
    fireEvent.keyDown(box, { key: "Enter" });
    await act(async () => undefined);
    expect(submit).toHaveBeenCalledWith(expect.any(String), "Hello", ["a"], [], [], []);
  });

  it("sends quotes beside the text, not in it", async () => {
    const quotes: Quote[] = [{ from: "side", text: "a hint", at: "msg_2:text", nth: 1 }];
    const { box, submit } = mount("use this", { quotes });
    fireEvent.keyDown(box, { key: "Enter" });
    await act(async () => undefined);
    expect(submit).toHaveBeenCalledWith(expect.any(String), "use this", [], [], [], quotes);
  });

  it("never selects previous-query results while the new mention lookup is pending", async () => {
    let finish!: (value: Awaited<ReturnType<typeof api.search>>) => void;
    vi.spyOn(api, "search").mockResolvedValueOnce({ kind: "file", results: [{ path: "old.txt" }] })
      .mockReturnValueOnce(new Promise((resolve) => { finish = resolve; }));
    const { box, submit } = mount("");
    fireEvent.change(box, { target: { value: "@old", selectionStart: 4 } });
    expect(await screen.findByRole("option", { name: "old.txt" })).toBeTruthy();
    fireEvent.change(box, { target: { value: "@new", selectionStart: 4 } });
    expect(screen.queryByRole("option", { name: "old.txt" })).toBeNull();
    fireEvent.keyDown(box, { key: "Enter" });
    expect(submit).not.toHaveBeenCalled();
    expect((box as HTMLTextAreaElement).value).toBe("@new");
    await act(async () => { finish({ kind: "file", results: [{ path: "new.txt" }] }); });
    fireEvent.keyDown(box, { key: "Enter" });
    expect((box as HTMLTextAreaElement).value).toBe("@[new.txt] ");
    expect(submit).not.toHaveBeenCalled();
  });

  it("keeps a picked file in the sentence, with the cursor after it", async () => {
    vi.spyOn(api, "search").mockResolvedValue({ kind: "file", results: [{ path: "src/主程序.py" }, { path: "a[1].py" }] });
    const { box, submit } = mount("");
    const field = box as HTMLTextAreaElement;
    fireEvent.change(box, { target: { value: "读 @主 并运行它", selectionStart: 4, selectionEnd: 4 } });
    fireEvent.mouseDown(await screen.findByRole("option", { name: "src/主程序.py" }));
    expect(field.value).toBe("读 @[src/主程序.py] 并运行它");
    expect(field.selectionStart).toBe("读 @[src/主程序.py] ".length);
    fireEvent.keyDown(box, { key: "Enter" });
    await act(async () => undefined);
    expect(submit.mock.calls[0]?.[1]).toBe("读 @[src/主程序.py] 并运行它");
  });

  it("lists files when @ is typed with an empty query", async () => {
    vi.spyOn(api, "references").mockResolvedValue({ results: [
      { kind: "file", path: "src/a.ts", name: "a.ts", project_id: "p1", external: false },
      { kind: "file", path: "src/b.ts", name: "b.ts", project_id: "p1", external: false },
    ] });
    const submit = vi.fn(async () => "accepted" as const);
    function Harness() {
      const [draft, setDraft] = useState<Draft>({ ...emptyDraft(), prompt: "" });
      return <Composer sessionId="session-a" projectId="p1" connection="connected" draft={draft}
        updateDraft={(_, patch) => setDraft(patch)} submit={submit} cancel={async () => undefined} running={false} />;
    }
    render(<Harness />);
    const box = screen.getByRole("textbox", { name: "Message Wright" });
    fireEvent.change(box, { target: { value: "@", selectionStart: 1 } });
    const listbox = await screen.findByRole("listbox");
    expect(listbox.textContent).toContain("↑↓");
    expect(screen.getByRole("option", { name: "src/a.ts" })).toBeTruthy();
    expect(screen.getByRole("option", { name: "src/b.ts" })).toBeTruthy();
    expect(document.querySelectorAll(".mention-menu.popup .pop-i .ic")).toHaveLength(2);
  });

  it("closes the mention menu when a filtered lookup has no matches", async () => {
    vi.spyOn(api, "references").mockResolvedValue({ results: [] });
    const submit = vi.fn(async () => "accepted" as const);
    function Harness() {
      const [draft, setDraft] = useState<Draft>({ ...emptyDraft(), prompt: "" });
      return <Composer sessionId="session-a" projectId="p1" connection="connected" draft={draft}
        updateDraft={(_, patch) => setDraft(patch)} submit={submit} cancel={async () => undefined} running={false} />;
    }
    render(<Harness />);
    const box = screen.getByRole("textbox", { name: "Message Wright" });
    fireEvent.change(box, { target: { value: "@nope", selectionStart: 5 } });
    await act(async () => undefined);
    expect(screen.queryByRole("listbox")).toBeNull();
  });

  it("lets Escape dismiss a mention lookup even before results arrive", async () => {
    vi.spyOn(api, "search").mockReturnValue(new Promise(() => undefined));
    const { box } = mount("");
    fireEvent.change(box, { target: { value: "@slow", selectionStart: 5 } });
    expect(screen.queryByRole("listbox")).toBeNull();
    fireEvent.keyDown(box, { key: "Escape" });
    expect(screen.queryByRole("listbox")).toBeNull();
  });

  it("keeps a relaxed permission mode and the context meter on the toolbar", () => {
    render(<Composer sessionId="session-a" connection="connected" draft={emptyDraft()} updateDraft={() => undefined}
      submit={async () => "accepted"} cancel={async () => undefined} running={false}
      currentModel="model-a" permissionMode="bypass" onPolicy={async () => undefined}
      context={<span>meter</span>} />);
    const permission = screen.getByRole("button", { name: /permission mode|权限模式/i });
    expect(permission.textContent).toContain("Full auto");
    expect(permission.getAttribute("title")).toMatch(/authorized directories|已授权目录/);
    expect(screen.getByText("model-a")).toBeTruthy();
    expect(screen.getByText("meter")).toBeTruthy();
  });

  it("offers auto review and says that it can be wrong", async () => {
    const onPolicy = vi.fn(async () => undefined);
    render(<Composer sessionId="session-a" connection="connected" draft={emptyDraft()} updateDraft={() => undefined}
      submit={async () => "accepted"} cancel={async () => undefined} running={false}
      currentModel="model-a" permissionMode="default" onPolicy={onPolicy} />);
    fireEvent.click(screen.getByRole("button", { name: /permission mode|权限模式/i }));
    const row = screen.getByText("Auto review").closest("button")!;
    expect(row.textContent).toMatch(/can be wrong/i);
    fireEvent.click(row);
    await waitFor(() => expect(onPolicy).toHaveBeenCalledWith(expect.objectContaining({ permission_mode: "auto" })));
  });

  it("puts a mode icon on each Agent / Plan / Ask row", () => {
    render(<Composer sessionId="session-a" connection="connected" draft={emptyDraft()} updateDraft={() => undefined}
      submit={async () => "accepted"} cancel={async () => undefined} running={false}
      currentModel="model-a" onPolicy={async () => undefined} />);
    fireEvent.click(screen.getByRole("button", { name: /interaction mode|交互/i }));
    expect(screen.getByText(/⇧Tab|Shift/i)).toBeTruthy();
    const items = screen.getAllByRole("menuitemradio");
    expect(items.map((item) => item.querySelector("svg.menu-icon, .menu-icon svg"))).toHaveLength(3);
    expect(items.every((item) => item.querySelector(".menu-icon svg"))).toBe(true);
    expect(items[0].querySelector(".menu-check, .mi-check")).toBeTruthy();
  });

  it("shows interaction mode and model as separate toolbar controls outside Agent", () => {
    render(<Composer sessionId="session-a" connection="connected" draft={emptyDraft()} updateDraft={() => undefined}
      submit={async () => "accepted"} cancel={async () => undefined} running={false}
      currentModel="model-a" interactionMode="plan" onPolicy={async () => undefined} />);
    expect(screen.getByRole("button", { name: /interaction mode|交互/i }).textContent).toContain("Plan");
    expect(screen.queryByRole("button", { name: /permission mode|权限模式/i })).toBeNull();
    expect(screen.getByText("model-a")).toBeTruthy();
  });

  it("offers the skills in use after the commands", async () => {
    vi.spyOn(api, "commands").mockResolvedValue([
      { name: "/status", description: "Show usage", usage: "/status" },
    ]);
    vi.spyOn(api, "skillSwitches").mockResolvedValue({ errors: [], locked: false, skills: [
      { id: "review", name: "review", description: "Review changes", enabled: true, off_here: false },
      { id: "hidden", name: "hidden", description: "Turned off", enabled: false, off_here: false },
      { id: "status", name: "status", description: "Same name as a command", enabled: true, off_here: false },
    ] });
    const { box } = mount("");
    fireEvent.change(box, { target: { value: "/", selectionStart: 1 } });
    await screen.findByRole("listbox");
    const names = screen.getAllByRole("option").map((option) => option.getAttribute("aria-label"));
    expect(names).toEqual(["/status", "/review"]);
  });

  it("offers the prompts of the session's MCP servers", async () => {
    vi.spyOn(api, "commands").mockResolvedValue([]);
    vi.spyOn(api, "skillSwitches").mockResolvedValue({ errors: [], locked: false, skills: [] });
    render(<Composer sessionId="session-a" connection="connected" draft={emptyDraft()} updateDraft={() => undefined}
      submit={async () => "accepted"} cancel={async () => undefined} running={false}
      mcpServers={[{ name: "github", status: "connected", tool_count: 1, prompts: [
        { command: "/mcp__github__review", description: "Review a change", arguments: [{ name: "change", required: true }, { name: "focus", required: false }] },
      ] }]} />);
    fireEvent.change(screen.getByRole("textbox"), { target: { value: "/mcp", selectionStart: 4 } });
    await screen.findByRole("listbox");
    const option = screen.getByRole("option");
    expect(option.getAttribute("aria-label")).toBe("/mcp__github__review");
    expect(option.textContent).toContain("change [focus] · Review a change");
  });
});
