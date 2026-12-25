import { act, renderHook } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { useWorkspaceLayout } from "./useWorkspaceLayout";

const original = window.innerWidth;

function resize(width: number) {
  Object.defineProperty(window, "innerWidth", { configurable: true, value: width });
  window.dispatchEvent(new Event("resize"));
}

afterEach(() => { resize(original); vi.unstubAllGlobals(); });

it("fits saved panel widths to the window and gives them back when it grows", () => {
  const saved = vi.fn();
  vi.stubGlobal("fetch", saved);
  resize(1920);
  const { result } = renderHook(() => useWorkspaceLayout());
  act(() => result.current.applyPreferences({ inspector_open: true, inspector_width: 655, sidebar_width: 400 }));
  expect([result.current.sidebarWidth, result.current.inspectorWidth]).toEqual([400, 655]);
  act(() => resize(1280));
  expect([result.current.sidebarWidth, result.current.inspectorWidth]).toEqual([384, 416]);
  act(() => result.current.setSidebarOpen(false));
  expect(result.current.inspectorWidth).toBe(655);
  act(() => { result.current.setSidebarOpen(true); resize(1920); });
  expect([result.current.sidebarWidth, result.current.inspectorWidth]).toEqual([400, 655]);
  expect(saved).not.toHaveBeenCalled();
});
