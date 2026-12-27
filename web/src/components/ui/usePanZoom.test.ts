import { expect, it } from "vitest";
import { zoomAt } from "./usePanZoom";

it("keeps the point under the pointer in place and stays within its limits", () => {
  const view = zoomAt({ scale: 1, x: 0, y: 0 }, 2, 100, -40);
  expect(view).toEqual({ scale: 2, x: -100, y: 40 });
  // Where the point was on the picture is where it still is.
  expect((100 - view.x) / view.scale).toBe(100);
  expect(zoomAt(view, 1000).scale).toBe(8);
  expect(zoomAt(view, 0.0001).scale).toBe(0.5);
});
