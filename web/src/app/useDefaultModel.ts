import { useEffect, useRef, useState } from "react";
import { api } from "../api";
import type { RuntimeSettingsView } from "../types";

/**
 * The model a new session starts with. The server decides it (``--model`` wins over the setting),
 * so it is asked again when the setting changes.
 */
export function useDefaultModel(project: Record<string, unknown> | null, view: RuntimeSettingsView | null): string {
  const setting = view?.settings ? String(view.settings.find((item) => item.key === "llm.model")?.value ?? "") : null;
  const known = useRef<string | null>(null);
  const [asked, setAsked] = useState<string | null>(null);
  useEffect(() => {
    if (setting === null || setting === known.current) return;
    const first = known.current === null;
    known.current = setting;
    if (first) return;
    api.project().then((fresh) => {
      if (known.current === setting) setAsked(String(fresh.default_model ?? ""));
    }).catch(() => undefined);
  }, [setting]);
  return asked ?? String(project?.default_model ?? "");
}
