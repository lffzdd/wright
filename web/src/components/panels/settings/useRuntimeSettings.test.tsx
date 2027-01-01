import { act, renderHook, waitFor } from "@testing-library/react";
import { expect, it, vi } from "vitest";
import { api } from "../../../api";
import type { RuntimeSettingsView } from "../../../types";
import { useRuntimeSettings } from "./useRuntimeSettings";

it("sends one save after the other, so the last answer holds them all", async () => {
  const stored: Record<string, unknown> = {};
  const view = () => ({
    paths: { user: "/settings.json" }, settings: Object.entries(stored).map(([key, value]) => ({ key, value })),
  }) as unknown as RuntimeSettingsView;
  vi.spyOn(api, "runtimeSettings").mockImplementation(() => Promise.resolve(view()));
  // The first takes longer, as a request may.
  vi.spyOn(api, "setRuntimeSetting").mockImplementation(async (_, { key, value }) => {
    await new Promise((done) => { setTimeout(done, key === "a" ? 30 : 0); });
    stored[key] = value;
    return view();
  });
  const { result } = renderHook(() => useRuntimeSettings(null, (work) => work()));
  await waitFor(() => expect(result.current.view).not.toBeNull());
  await act(() => Promise.all([result.current.save("a", 1, "user"), result.current.save("b", 2, "user")]));
  expect(result.current.item("a")?.value).toBe(1);
  expect(result.current.item("b")?.value).toBe(2);
});
