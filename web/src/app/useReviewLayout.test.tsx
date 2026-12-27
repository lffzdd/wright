import { act, renderHook } from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { useReviewLayout } from "./useReviewLayout";
import { useWorkspaceLayout } from "./useWorkspaceLayout";

const original = window.innerWidth;

function resize(width: number) {
  Object.defineProperty(window, "innerWidth", { configurable: true, value: width });
  window.dispatchEvent(new Event("resize"));
}

const ALONE = { beside: [], columns: false };
const saved = vi.fn();
beforeEach(() => { localStorage.clear(); saved.mockReset(); vi.stubGlobal("fetch", saved); });
afterEach(() => { resize(original); vi.unstubAllGlobals(); });

function start(width = 1600) {
  resize(width);
  const { result } = renderHook(() => {
    const layout = useWorkspaceLayout();
    return { layout, review: useReviewLayout(layout, true) };
  });
  act(() => result.current.layout.applyPreferences({ inspector_open: true, inspector_width: 400, sidebar_width: 280 }));
  const show = (tab: "task" | "changes" | "files" | "page:http://localhost:1/") => act(() =>
    result.current.layout.inspectorView.onTab({ ...ALONE, tab }));
  const now = () => [result.current.review.sidebarOpen, result.current.review.inspectorWidth];
  return { result, show, now };
}

it("takes half the window for the changes and gives everything back afterwards", () => {
  const { show, now } = start();
  expect(now()).toEqual([true, 400]);
  show("changes");
  expect(now()).toEqual([false, 800]);
  show("files");
  expect(now()).toEqual([false, 800]);
  show("task");
  expect(now()).toEqual([true, 400]);
  show("files");
  expect(now()).toEqual([true, 400]);
  expect(saved).not.toHaveBeenCalled();
});

it("gives a page the same room", () => {
  const { show, now } = start();
  show("page:http://localhost:1/");
  expect(now()).toEqual([false, 800]);
});

it("lets the person bring the session list back, and leaves the conversation its room", () => {
  const { result, show, now } = start(1300);
  show("changes");
  act(() => result.current.review.toggleRail());
  expect(now()).toEqual([true, 510]);
  act(() => result.current.review.commitInspectorWidth(5000));
  expect(now()).toEqual([true, 540]);
});

it("remembers the width of a review apart from the usual one", () => {
  const { result, show, now } = start();
  show("changes");
  act(() => result.current.review.commitInspectorWidth(950));
  show("task");
  expect(now()).toEqual([true, 400]);
  show("changes");
  expect(now()).toEqual([false, 950]);
  expect(saved).not.toHaveBeenCalled();
});

it("gives two tabs side by side the same room, until they are together again", () => {
  const { result, now } = start();
  act(() => result.current.layout.inspectorView.onTab({ tab: "files", beside: ["task"], columns: true }));
  expect(now()).toEqual([false, 800]);
  act(() => result.current.layout.inspectorView.onTab({ ...ALONE, tab: "task" }));
  expect(now()).toEqual([true, 400]);
});

it("drops half-screen review on session switch and skips it when changes are not reviewable", () => {
  resize(1600);
  const { result, rerender } = renderHook(
    ({ sid, allow }: { sid: string; allow: boolean }) => {
      const layout = useWorkspaceLayout();
      return { layout, review: useReviewLayout(layout, true, sid, allow) };
    },
    { initialProps: { sid: "s1", allow: true } },
  );
  act(() => result.current.layout.applyPreferences({ inspector_open: true, inspector_width: 400, sidebar_width: 280 }));
  act(() => result.current.layout.inspectorView.onTab({ ...ALONE, tab: "changes", owner: "s1" }));
  expect(result.current.review.reviewing).toBe(true);

  // Switching to s2 must not inherit s1's stale changes tab before s2 mounts its own tab.
  rerender({ sid: "s2", allow: true });
  expect(result.current.review.reviewing).toBe(false);
  act(() => result.current.layout.inspectorView.onTab({ ...ALONE, tab: "files", owner: "s2" }));
  expect(result.current.review.reviewing).toBe(false);

  // Non-Git empty session keeps normal inspector width on Changes tab.
  rerender({ sid: "s2", allow: false });
  act(() => result.current.layout.inspectorView.onTab({ ...ALONE, tab: "changes", owner: "s2" }));
  expect(result.current.review.reviewing).toBe(false);
});

it("keeps inspector docked side-by-side at 960px when sidebar is a drawer", () => {
  resize(960);
  vi.stubGlobal("matchMedia", vi.fn((query: string) => ({
    matches: query.includes("1024"),
    addEventListener: vi.fn(),
    removeEventListener: vi.fn(),
  })));
  const { result } = renderHook(() => {
    const layout = useWorkspaceLayout();
    return { layout, review: useReviewLayout(layout, true, "s1", true) };
  });
  expect(result.current.layout.compactViewport).toBe(true);
  expect(result.current.layout.inspectorCompact).toBe(false);
  act(() => result.current.layout.inspectorView.onTab({ ...ALONE, tab: "changes", owner: "s1" }));
  expect(result.current.review.reviewing).toBe(true);
  expect(result.current.review.inspectorWidth).toBe(480);
});
