import { useCallback, useEffect, useRef, useState } from "react";
import { copyText } from "./browser";

export type CopyStatus = "idle" | "copied" | "failed";

/** Copies text to the clipboard and exposes transient feedback with unmount-safe cleanup. */
export function useCopyFeedback(ms = 1800) {
  const [status, setStatus] = useState<CopyStatus>("idle");
  const timer = useRef<number | null>(null);
  useEffect(() => () => {
    if (timer.current !== null) window.clearTimeout(timer.current);
  }, []);
  const copy = useCallback(async (source: string | (() => Promise<string>)): Promise<boolean> => {
    if (timer.current !== null) window.clearTimeout(timer.current);
    try {
      const text = typeof source === "function" ? await source() : source;
      await copyText(text);
      setStatus("copied");
      timer.current = window.setTimeout(() => setStatus("idle"), ms);
      return true;
    } catch {
      setStatus("failed");
      timer.current = window.setTimeout(() => setStatus("idle"), ms);
      return false;
    }
  }, [ms]);
  return { copied: status === "copied", failed: status === "failed", status, copy };
}
