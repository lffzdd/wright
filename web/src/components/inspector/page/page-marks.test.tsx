import { act, cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { api } from "../../../api";
import type { FromPage, Picked } from "../../../picker/protocol";
import { AttachmentChips } from "../../composer/AttachmentChips";
import { emptyDraft, type Draft } from "../../composer/draft";
import { SentQuotes } from "../../quote/SentQuotes";
import { PagePane } from "../PagePane";
import { describePicked, markQuote } from "./pageMark";
import { PageMarksContext, type PageMarks } from "./pageMarks";
import { pictureOf } from "./picture";

// jsdom draws nothing.
vi.mock("./picture", () => ({ pictureOf: vi.fn() }));

afterEach(() => { cleanup(); vi.restoreAllMocks(); });
beforeEach(() => { vi.spyOn(api, "localPage").mockResolvedValue({ state: "ok", frame: "http://127.0.0.1:41000/" }); });

const box = { x: 10, y: 20, width: 80, height: 30 };
const picked: Picked = {
  elements: [{
    tag: "button", id: "save", classes: ["btn"], attributes: { type: "submit" }, text: "Save", selector: "#save", box,
    styles: { color: "red" }, components: ["SaveButton", "App"], source: "src/SaveButton.tsx",
  }],
  page: "http://localhost:5173", path: "/settings?tab=1", view: { width: 700, height: 500 },
};

it("describes what is picked for the agent", () => {
  expect(describePicked(picked)).toBe([
    '<button id="save" class="btn" type="submit">', '  text: "Save"', "  component: SaveButton < App",
    "  source: src/SaveButton.tsx", "  selector: #save", "  box: 80×30 at (10, 20)", "  style: color: red", "window: 700×500",
  ].join("\n"));
  const area = markQuote("a", { ...picked, elements: [...picked.elements, ...picked.elements], area: box }, " wider ", "Area");
  expect(area).toMatchObject({
    from: "page", mark: "a", note: "wider", label: "Area · SaveButton “Save” +1", url: "http://localhost:5173/settings?tab=1",
  });
  expect(area.text).toMatch(/^an area of 80×30 at \(10, 20\), which holds:\n1\. <button/);
  // An address off this machine cannot come from a page shown here.
  expect(markQuote("a", { ...picked, page: "https://evil.example" }, "", "Area").url).toBe("");
});

async function open(marks: PageMarks) {
  const view = (value: PageMarks) => <PageMarksContext.Provider value={value}>
    <PagePane url="http://localhost:5173/" shown ports={[]} onOpen={vi.fn()} /></PageMarksContext.Provider>;
  const { container, rerender } = render(view(marks));
  await waitFor(() => expect(container.querySelector("iframe")).toBeTruthy());
  const page = container.querySelector("iframe")!.contentWindow!;
  const told = vi.spyOn(page, "postMessage").mockImplementation(() => undefined);
  const say = (data: FromPage, source: Window = page) => act(async () => {
    window.dispatchEvent(new MessageEvent("message", { data, source, origin: "http://127.0.0.1:41000" }));
  });
  return { say, told, show: (value: PageMarks) => rerender(view(value)) };
}
const button = () => screen.getByRole("button", { name: "Point at something on the page" }) as HTMLButtonElement;

it("adds a note about the picked element to the message, with the picture the page made", async () => {
  const add = vi.fn(async () => undefined);
  const { say, told, show } = await open({ marks: [], add });
  expect(button().disabled).toBe(true);
  await say({ wright: "ready" });
  fireEvent.click(button());
  expect(told).toHaveBeenLastCalledWith({ wright: "pick", on: true }, "http://127.0.0.1:41000");
  // Only the page in this frame is heard.
  await say({ wright: "picked", picked, box }, window);
  expect(screen.queryByRole("form")).toBeNull();
  await say({ wright: "picked", picked, box });
  const note = screen.getByRole("textbox", { name: "Note about this part of the page" });
  expect(document.activeElement).toBe(note);
  fireEvent.change(note, { target: { value: "wider" } });
  fireEvent.keyDown(note, { key: "Enter", isComposing: true });
  fireEvent.keyDown(note, { key: "Enter" });
  const keep = told.mock.calls.map(([message]) => message as { wright: string; id: string }).find((item) => item.wright === "keep")!;
  expect(add).not.toHaveBeenCalled();
  const picture = new Blob(["png"]);
  const drawing = { svg: "<svg/>", width: 9, height: 9, scale: 1 };
  vi.mocked(pictureOf).mockResolvedValue(picture);
  await say({ wright: "kept", id: keep.id, drawing });
  expect(pictureOf).toHaveBeenCalledWith(drawing);
  expect(add).toHaveBeenCalledExactlyOnceWith(expect.objectContaining({ mark: keep.id, note: "wider" }), picture, false);
  expect(screen.queryByRole("form")).toBeNull();
  // Pointing goes on until the message with the marks is sent.
  expect(button().getAttribute("aria-pressed")).toBe("true");
  show({ marks: [markQuote(keep.id, picked, "wider", "Area")], add });
  expect(told).toHaveBeenLastCalledWith({ wright: "pins", pins: [{ id: keep.id, number: 1 }] }, "http://127.0.0.1:41000");
  show({ marks: [], add });
  await waitFor(() => expect(button().getAttribute("aria-pressed")).toBe("false"));
});

it("sends at once with ⌘ and Enter, and Escape drops the pick before it ends pointing", async () => {
  const add = vi.fn(async () => undefined);
  const { say, told } = await open({ marks: [], add });
  await say({ wright: "ready" });
  await say({ wright: "key", key: "toggle" });
  await say({ wright: "picked", picked, box });
  await say({ wright: "key", key: "escape" });
  expect(screen.queryByRole("form")).toBeNull();
  expect(button().getAttribute("aria-pressed")).toBe("true");
  await say({ wright: "picked", picked, box });
  fireEvent.keyDown(screen.getByRole("textbox", { name: /Note about/ }), { key: "Enter", metaKey: true });
  const { id } = told.mock.calls.map(([message]) => message as { wright: string; id: string }).filter((item) => item.wright === "keep")[0];
  await say({ wright: "kept", id, drawing: null });
  expect(add).toHaveBeenCalledWith(expect.anything(), null, true);
  expect(button().getAttribute("aria-pressed")).toBe("false");
});

it("shows a mark once, with its picture, and removes both together", async () => {
  const remove = vi.spyOn(api, "deleteAttachment").mockResolvedValue(undefined as never);
  const image = { id: "att_1", filename: "page-a.png", media_type: "image/png", size: 1, width: 1, height: 1 };
  let draft: Draft = { ...emptyDraft(), attachments: [image], quotes: [{ ...markQuote("a", picked, "wider", "Area"), image: "att_1" }] };
  const update = (_id: string, patch: (current: Draft) => Draft) => { draft = patch(draft); };
  const { container } = render(<AttachmentChips sessionId="s" draft={draft} updateDraft={update} />);
  expect(container.querySelectorAll(".chip")).toHaveLength(1);
  expect(container.querySelector(".chip")!.textContent).toBe("1wider");
  expect(container.querySelector("img")!.getAttribute("src")).toContain("att_1");
  await act(async () => { fireEvent.click(screen.getByRole("button", { name: /Remove/ })); });
  expect(remove).toHaveBeenCalledWith("s", "att_1");
  expect([draft.quotes, draft.attachments]).toEqual([[], []]);
});

it("shows in the sent message which part of the page it was about", () => {
  render(<SentQuotes quotes={[markQuote("a", picked, "wider", "Area")]} />);
  expect(screen.getByText("SaveButton “Save”: wider")).toBeTruthy();
  expect(screen.queryByRole("button")).toBeNull();
});
