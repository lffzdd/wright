import { expect, it, vi } from "vitest";
import { followPointer } from "./pointerDrag";

it.each(["pointerup", "pointercancel"])("stops following at %s", (end) => {
  const move = vi.fn();
  const done = vi.fn();
  followPointer("dragging", move, done);
  expect(document.body.classList.contains("dragging")).toBe(true);
  window.dispatchEvent(new Event("pointermove"));
  window.dispatchEvent(new Event(end));
  window.dispatchEvent(new Event("pointermove"));
  window.dispatchEvent(new Event("pointerup"));
  expect(move).toHaveBeenCalledTimes(1);
  expect(done).toHaveBeenCalledTimes(1);
  expect(document.body.classList.contains("dragging")).toBe(false);
});

it("drops a drag without ending it", () => {
  const move = vi.fn();
  const done = vi.fn();
  const drop = followPointer("dragging", move, done);
  drop();
  window.dispatchEvent(new Event("pointermove"));
  window.dispatchEvent(new Event("pointerup"));
  expect(move).not.toHaveBeenCalled();
  expect(done).not.toHaveBeenCalled();
  expect(document.body.classList.contains("dragging")).toBe(false);
});
