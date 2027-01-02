import { act, cleanup, fireEvent, render, screen } from "@testing-library/react";
import { useState } from "react";
import { afterEach, expect, it, vi } from "vitest";
import { blank } from "../../app/useWorkEditor";
import { WorksContext } from "../../app/useWorks";
import { messageCaret, messageText, placeMessageCaret, typeMessage } from "../../testing/messageBox";
import { MessageBox } from "./MessageBox";

afterEach(cleanup);

const works = [{ ...blank("写作"), id: "w1", icon: "pen", color: "violet" }];

function mount(text = "", keys: (event: KeyboardEvent) => boolean = () => false) {
  const files = vi.fn();
  let put!: (value: string) => void;
  function Harness() {
    const [value, setValue] = useState(text);
    put = setValue;
    return <WorksContext value={{ find: () => undefined, save: vi.fn(), mentions: { works, sessions: [], current: "wright" } }}>
      <MessageBox ref={null} label="Message" placeholder="Say it" value={value} onChange={setValue} onSelect={vi.fn()}
        onBlur={vi.fn()} onFiles={files} onKeyDown={keys} /></WorksContext>;
  }
  const { container } = render(<Harness />);
  const box = screen.getByRole("textbox", { name: "Message" });
  const key = (name: string, more = {}) => fireEvent.keyDown(box, { key: name, ...more });
  const chips = () => [...container.querySelectorAll<HTMLElement>(".mention-chip")]
    .map((chip) => `${chip.dataset.kind}:${chip.textContent}`);
  return { box, key, chips, files, put: (value: string) => act(() => put(value)), container };
}

it("shows what is named as chips, and keeps the text as it is sent", () => {
  const text = "让 @[写作] 照 @[修登录 #aaaaaa] 改 @[src/a.ts]，@[没写完";
  const { box, chips } = mount(text);
  expect(chips()).toEqual(["preset:写作", "conversation:修登录", "file:a.ts"]);
  expect(messageText(box)).toBe(text);
});

it("takes a chip off with one Backspace, and brings it back with undo", () => {
  const { box, key, chips } = mount("让 ");
  typeMessage(box, "让 @[写作]");
  key("Backspace");
  expect(messageText(box)).toBe("让 ");
  expect(chips()).toEqual([]);
  key("z", { ctrlKey: true, metaKey: /Mac/.test(navigator.platform) });
  expect(chips()).toEqual(["preset:写作"]);
});

it("moves the cursor over a chip in one step", () => {
  const { box, key } = mount("a@[写作]b");
  placeMessageCaret(box, 1);
  key("ArrowRight", { shiftKey: true });
  expect(messageCaret(box)).toBe("a@[写作]".length);
});

it("starts a line with an Enter that nobody else takes", () => {
  const { box, key } = mount("a", (event) => event.key === "Enter" && !event.shiftKey);
  key("Enter");
  expect(messageText(box)).toBe("a");
  key("Enter", { shiftKey: true });
  expect(messageText(box)).toBe("a\n");
});

it("has nothing to undo after the text was sent or came from elsewhere", () => {
  const { box, key, put, container } = mount();
  expect(container.querySelector(".message-placeholder")?.textContent).toBe("Say it");
  typeMessage(box, "first");
  expect(container.querySelector(".message-placeholder")).toBeNull();
  put("");
  key("z", { ctrlKey: true });
  expect(messageText(box)).toBe("");
  put("from\r\nelsewhere");
  expect(messageText(box)).toBe("from\nelsewhere");
  expect(messageCaret(box)).toBe("from\nelsewhere".length);
});

it("hands over files that are pasted, and lets dropped ones go to the composer", () => {
  const { box, files } = mount("a");
  const shot = new File(["x"], "shot.png", { type: "image/png" });
  fireEvent.paste(box, { clipboardData: { files: [shot], items: [] } });
  expect(files).toHaveBeenCalledWith([shot]);
  expect(fireEvent.drop(box, { dataTransfer: { files: [shot], items: [] } })).toBe(false);
  expect(messageText(box)).toBe("a");
});

it("passes the cursor on to the box that takes its place, unless it is elsewhere by then", () => {
  const first = mount("a");
  act(() => first.box.focus());
  cleanup();
  const { box } = mount();
  expect(document.activeElement).toBe(box);
  cleanup();
  const button = document.body.appendChild(document.createElement("button"));
  button.focus();
  mount();
  expect(document.activeElement).toBe(button);
  button.remove();
});
