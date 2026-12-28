import { useEffect, useRef, useState } from "react";
import { api } from "../../../api";
import type { ProviderForm, ProviderStatus, RuntimeSettingsView } from "../../../types";
import type { SectionContext } from "./entries";
import { catalogForRefs } from "./modelCatalog";

type Changes = Partial<Pick<ProviderStatus, "name" | "base_url" | "protocol" | "enabled" | "manual_models">>;

/** The main model for someone who just connected their first provider; nothing once one is chosen. */
export function firstMainModel(view: RuntimeSettingsView, provider: string): string | undefined {
  if (view.settings.find((item) => item.key === "llm.model")?.value) return undefined;
  const choices = catalogForRefs(view.models, view.models?.role_choices ?? [])
    .filter((model) => model.provider === provider);
  return (choices.find((model) => model.preset) ?? choices[0])?.ref;
}

/** Provider edits. Each one reloads the settings view and the key list, which follows the providers. */
export function useProviderActions(ctx: Pick<SectionContext, "run" | "runtime" | "secrets">) {
  const act = async <T,>(work: () => Promise<T>): Promise<T | undefined> => {
    const result = await ctx.run(work);
    if (result !== undefined) {
      ctx.secrets.reload();
      await ctx.runtime.reload();
    }
    return result;
  };
  return {
    add: (form: ProviderForm) => ctx.run(() => api.addProvider(form)),
    update: (id: string, changes: Changes) => act(() => api.updateProvider(id, changes)),
    remove: (id: string) => act(() => api.removeProvider(id)),
    refresh: async (id: string) => {
      const view = await ctx.run(async () => {
        try {
          const result = await api.refreshProviderModels(id);
          if (result?.error) throw new Error(result.error);
        } catch (error) {
          await ctx.runtime.reload();
          throw error;
        }
        return ctx.runtime.reload();
      }, { success: false });
      const model = view && firstMainModel(view, id);
      if (model) await ctx.runtime.save("llm.model", model, "user");
    },
  };
}
export type ProviderActions = ReturnType<typeof useProviderActions>;

const SIGN_IN_WAIT_MS = 180_000;

/**
 * Sign in with ChatGPT: opens the sign-in page, then polls until the
 * profile shows up, the wait runs out, or the person cancels.
 */
export function useChatGPTSignIn(ctx: Pick<SectionContext, "run" | "runtime" | "projectId">, onSignedIn: () => void) {
  const [waiting, setWaiting] = useState(false);
  const [timedOut, setTimedOut] = useState(false);
  // The server's reason when the browser comes back with a failed sign-in.
  const [failure, setFailure] = useState("");
  // The sign-in page, for when the browser does not let us open it.
  const [page, setPage] = useState("");
  const cancelled = useRef(false);
  useEffect(() => () => { cancelled.current = true; }, []);
  const start = async () => {
    setTimedOut(false);
    setFailure("");
    const login = await ctx.run(() => api.chatgptLogin());
    if (login === undefined) return;
    window.open(login.url, "_blank", "noopener");
    setPage(login.url);
    cancelled.current = false;
    setWaiting(true);
    const deadline = Date.now() + SIGN_IN_WAIT_MS;
    try {
      while (!cancelled.current && Date.now() < deadline) {
        const view = await api.runtimeSettings(ctx.projectId);
        if (view.chatgpt?.connected) { onSignedIn(); return; }
        if (view.chatgpt?.login_error) { setFailure(view.chatgpt.login_error); return; }
        await new Promise((resolve) => setTimeout(resolve, 1000));
      }
      if (!cancelled.current) setTimedOut(true);
    } finally {
      setWaiting(false);
      ctx.runtime.reload();
    }
  };
  const signOut = async () => {
    if (await ctx.run(() => api.chatgptLogout()) !== undefined) ctx.runtime.reload();
  };
  return { waiting, page, timedOut, failure, start, cancel: () => { cancelled.current = true; }, signOut };
}
