import { act, cleanup, fireEvent, render } from "@testing-library/react";
import { useRef } from "react";
import { afterEach, expect, it, vi } from "vitest";
import { useStickyScroll } from "./timelineHooks";

afterEach(() => { VIEW = 400; cleanup(); sessionStorage.clear(); vi.unstubAllGlobals(); });

let VIEW = 400;
let resized: () => void = () => undefined;

function Box({ restore = false, followSeq = 0 }: { restore?: boolean; followSeq?: number }) {
  const scroller = useRef<HTMLDivElement>(null);
  const { stuck, onScroll } = useStickyScroll(scroller, {
    restore, scrollKey: "k", growth: { history: 0 }, followSeq,
  });
  return <div ref={scroller} data-testid="box" data-stuck={stuck} onScroll={onScroll}><p /></div>;
}

/** A scroll box whose content height is set by hand, and which clamps its position as a browser does. */
function setup(props?: { restore?: boolean; followSeq?: number }) {
  vi.stubGlobal("ResizeObserver", class {
    constructor(callback: () => void) { resized = callback; }
    observe() { /* Fired by hand. */ }
    disconnect() { /* Nothing is held. */ }
  });
  const view = render(<Box {...props} />);
  const node = view.getByTestId("box");
  let height = 1000;
  let top = 600;
  const move = (next: number) => { top = Math.max(0, Math.min(next, height - VIEW)); };
  Object.defineProperties(node, {
    clientHeight: { get: () => VIEW },
    scrollHeight: { get: () => height },
    scrollTop: { get: () => top, set: move },
    scrollTo: { value: (to: { top: number }) => move(to.top) },
  });
  fireEvent.scroll(node);
  return {
    node, move, rerender: view.rerender,
    /** The height changes, the browser keeps the position valid and then reports the new size. */
    resize: (next: number) => { height = next; move(top); act(() => resized()); },
    height: (next: number) => { height = next; },
    top: () => top,
  };
}

it("keeps following when the content gets shorter and then longer", () => {
  const box = setup();
  box.resize(700);
  expect(box.top()).toBe(300);
  // More arrives before the browser tells about the move.
  box.height(1500);
  fireEvent.scroll(box.node);
  expect(box.node.dataset.stuck).toBe("true");
});

it("stops following when the reader scrolls up", () => {
  const box = setup();
  box.move(200);
  fireEvent.scroll(box.node);
  expect(box.node.dataset.stuck).toBe("false");
});

it("keeps following when the window is resized and the browser moves the view", () => {
  const box = setup();
  VIEW = 500;
  box.height(1600);
  box.move(300);
  // The scroll event of the new layout comes before the resize is reported.
  fireEvent.scroll(box.node);
  act(() => resized());
  expect(box.node.dataset.stuck).toBe("true");
  expect(box.top()).toBe(1100);
});

it("offers the way back only from further up, and once new output makes it far", () => {
  const box = setup();
  box.move(520);
  fireEvent.scroll(box.node);
  expect(box.node.dataset.stuck).toBe("true");
  box.resize(1400);
  expect(box.top()).toBe(520);
  expect(box.node.dataset.stuck).toBe("false");
});

it("keeps following when a card is laid out anew before the browser tells about the move", async () => {
  const box = setup();
  box.resize(700);
  box.height(1500);
  await act(async () => { box.node.firstElementChild!.append(document.createElement("i")); });
  expect(box.top()).toBe(1100);
  // The content was short once more, and is long again.
  box.move(500);
  await act(async () => { box.node.firstElementChild!.append(document.createElement("i")); });
  fireEvent.scroll(box.node);
  expect(box.node.dataset.stuck).toBe("true");
  expect(box.top()).toBe(1100);
});

it("unpins immediately on a gentle upward scroll even within 48px of the bottom", () => {
  const box = setup();
  // Gently scroll up 16px (still within 48px of bottom): streaming must not yank back.
  box.move(584);
  fireEvent.scroll(box.node);
  box.resize(1300);
  expect(box.top()).toBe(584);
});

it("keeps following while a fold closes frame by frame", () => {
  const box = setup();
  // Each frame is a little shorter, and its scroll event comes before the observer's report.
  for (const height of [990, 985, 982]) {
    box.height(height);
    box.move(box.top());
    fireEvent.scroll(box.node);
  }
  box.resize(1500);
  expect(box.top()).toBe(1100);
  expect(box.node.dataset.stuck).toBe("true");
});

it("saves numeric scroll position after a gentle upward scroll and re-pins when followSeq advances", () => {
  const box = setup({ restore: true, followSeq: 0 });
  box.move(580);
  fireEvent.scroll(box.node);
  expect(sessionStorage.getItem("k")).toBe("580");

  // Even after tocjump unpins far up, submitting a new message (followSeq) brings the view back to bottom.
  box.move(100);
  fireEvent.scroll(box.node);
  act(() => { box.node.dispatchEvent(new Event("tocjump")); });
  box.rerender(<Box restore followSeq={1} />);
  expect(box.top()).toBe(600);
  expect(box.node.dataset.stuck).toBe("true");
  expect(sessionStorage.getItem("k")).toBe("bottom");
});
