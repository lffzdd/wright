import { renderHook, waitFor } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { api } from "../api";
import type { RuntimeSettingsView } from "../types";
import { useDefaultModel } from "./useDefaultModel";

afterEach(() => { vi.restoreAllMocks(); });

const view = (model: string) => ({ settings: [{ key: "llm.model", value: model }] }) as unknown as RuntimeSettingsView;

it("follows the default model when it is changed in settings", async () => {
  const project = vi.spyOn(api, "project").mockResolvedValue({ default_model: "openai/b" });
  const { result, rerender } = renderHook(({ settings }) => useDefaultModel({ default_model: "openai/a" }, settings),
    { initialProps: { settings: view("openai/a") } });
  expect(result.current).toBe("openai/a");
  expect(project).not.toHaveBeenCalled();

  rerender({ settings: view("openai/b") });

  await waitFor(() => expect(result.current).toBe("openai/b"));
});
