import { act, renderHook } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { api } from "../../../api";
import type { RuntimeSettingsView } from "../../../types";
import { useChatGPTSignIn } from "./providers";

afterEach(() => { vi.restoreAllMocks(); });

it("stops waiting and keeps the reason when the browser sign-in fails", async () => {
  vi.spyOn(api, "chatgptLogin").mockResolvedValue({ ok: true, connected: false, sharing: false, email: "", usage_url: "" });
  vi.spyOn(api, "runtimeSettings").mockResolvedValue({
    chatgpt: { connected: false, sharing: false, email: "", usage_url: "", login_error: "ChatGPT sign-in was denied" },
  } as unknown as RuntimeSettingsView);
  const reload = vi.fn();
  const onSignedIn = vi.fn();
  const ctx = { run: <T,>(task: () => Promise<T>) => task(), runtime: { reload }, projectId: null };
  const { result } = renderHook(() => useChatGPTSignIn(ctx as never, onSignedIn));

  await act(async () => { await result.current.start(); });

  expect(result.current.failure).toBe("ChatGPT sign-in was denied");
  expect(result.current.waiting).toBe(false);
  expect(result.current.timedOut).toBe(false);
  expect(onSignedIn).not.toHaveBeenCalled();
});
