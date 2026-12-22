import { cleanup, fireEvent, renderHook, waitFor } from "@testing-library/react";
import { afterEach, expect, it } from "vitest";
import { useRevealCall } from "./timelineHooks";

afterEach(cleanup);

/** A 300px view of a long page with one call at `place`, which the test can move; scrolls are instant. */
function page(place: number) {
  const node = document.createElement("div");
  node.innerHTML = '<div data-call-id="c1"><section></section></div>';
  const at = { place };
  const seen: Array<{ top: number; marked: boolean }> = [];
  Object.defineProperties(node, { clientHeight: { value: 300 }, scrollHeight: { value: 5000 } });
  const target = node.firstElementChild as HTMLElement;
  target.getBoundingClientRect = () => ({ top: at.place - node.scrollTop }) as DOMRect;
  node.scrollTo = ((options: ScrollToOptions) => {
    seen.push({ top: options.top ?? 0, marked: target.querySelector("[data-reveal=on]") !== null });
    node.scrollTop = options.top ?? 0;
    // Its turn unfolds while the page scrolls.
    if (seen.length === 1) at.place += 800;
  }) as typeof node.scrollTo;
  const scroller = { current: node };
  const reveal = { callId: "c1", request: 1 };
  renderHook(() => useRevealCall(scroller, reveal));
  return { node, target, seen };
}
const marked = (target: HTMLElement) => target.querySelector("[data-reveal=on]") !== null;

it("goes to where a call ends up, and marks it only once it is there", async () => {
  const { node, target, seen } = page(1000);
  await waitFor(() => expect(marked(target)).toBe(true));
  expect(node.scrollTop).toBe(1700);
  expect(seen).toEqual([{ top: 900, marked: false }, { top: 1700, marked: false }]);
});

it("keeps the mark until the reader does something", async () => {
  const { target } = page(1000);
  await waitFor(() => expect(marked(target)).toBe(true));
  fireEvent.mouseMove(window);
  expect(marked(target)).toBe(true);
  fireEvent.wheel(window);
  expect(marked(target)).toBe(false);
});

it("stops scrolling for a reader who scrolls first", async () => {
  const { target, seen } = page(1000);
  fireEvent.wheel(window);
  await new Promise((done) => { setTimeout(done, 200); });
  expect(seen).toEqual([]);
  expect(marked(target)).toBe(false);
});
