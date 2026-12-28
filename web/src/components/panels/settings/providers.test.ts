import { act, renderHook } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { api } from "../../../api";
import type { RuntimeSettingsView } from "../../../types";
import { useChatGPTSignIn, useProviderActions } from "./providers";

afterEach(() => { vi.restoreAllMocks(); });

it("opens the sign-in page here, stops waiting and keeps the reason when the browser sign-in fails", async () => {
  vi.spyOn(api, "chatgptLogin").mockResolvedValue({ ok: true, url: "https://auth.openai.com/x", connected: false, sharing: false, email: "", usage_url: "" });
  vi.spyOn(api, "runtimeSettings").mockResolvedValue({
    chatgpt: { connected: false, sharing: false, email: "", usage_url: "", login_error: "ChatGPT sign-in was denied" },
  } as unknown as RuntimeSettingsView);
  const open = vi.spyOn(window, "open").mockReturnValue(null);
  const reload = vi.fn();
  const onSignedIn = vi.fn();
  const ctx = { run: <T,>(task: () => Promise<T>) => task(), runtime: { reload }, projectId: null };
  const { result } = renderHook(() => useChatGPTSignIn(ctx as never, onSignedIn));

  await act(async () => { await result.current.start(); });
  expect(open).toHaveBeenCalledWith("https://auth.openai.com/x", "_blank", "noopener");
  expect(result.current.page).toBe("https://auth.openai.com/x");

  expect(result.current.failure).toBe("ChatGPT sign-in was denied");
  expect(result.current.waiting).toBe(false);
  expect(result.current.timedOut).toBe(false);
  expect(onSignedIn).not.toHaveBeenCalled();
});

const connected = (main: string) => ({
  settings: [{ key: "llm.model", value: main }],
  models: {
    config: { path: "", error: "" }, templates: [],
    providers: [{ id: "openai", name: "OpenAI", status: "ready" }, { id: "zhipu", name: "Zhipu", status: "ready" }],
    models: [
      { ref: "openai/new", name: "new", provider: "openai" }, { ref: "zhipu/glm", name: "glm", provider: "zhipu", preset: true },
      { ref: "openai/main", name: "main", provider: "openai", preset: true },
    ],
    role_choices: ["zhipu/glm", "openai/new", "openai/main"],
  },
}) as unknown as RuntimeSettingsView;

it.each([
  ["", undefined, [["llm.model", "openai/main", "user"]]],
  ["zhipu/glm", undefined, []],
  ["", "the key was refused", []],
])("gives the first connected provider the main role: main %j, failure %j", async (main, error, saved) => {
  vi.spyOn(api, "refreshProviderModels").mockResolvedValue({ error } as never);
  const save = vi.fn();
  const run = async <T,>(task: () => Promise<T>) => task().catch(() => undefined);
  const ctx = { run, secrets: { reload: vi.fn() }, runtime: { reload: async () => connected(main), save } };
  const { result } = renderHook(() => useProviderActions(ctx as never));

  await result.current.refresh("openai");

  expect(save.mock.calls).toEqual(saved);
});
