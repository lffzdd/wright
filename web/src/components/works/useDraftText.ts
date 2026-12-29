import { useEffect, useEffectEvent, useRef, useState } from "react";

const PAUSE_MS = 700;

/** What is typed in a field that saves itself: after a pause, and at the latest when the field is left. */
export function useDraftText(saved: string, commit: (text: string) => void, required = false) {
  const [typed, setTyped] = useState<string | null>(null);
  const waiting = useRef<string | null>(null);
  const save = () => {
    const text = waiting.current;
    waiting.current = null;
    if (text !== null && text !== saved && (!required || text.trim())) commit(text);
  };
  const flush = useEffectEvent(save);
  useEffect(() => {
    if (typed === null) return undefined;
    const timer = window.setTimeout(() => flush(), PAUSE_MS);
    return () => window.clearTimeout(timer);
  }, [typed]);
  // Leaving the page counts as leaving the field.
  useEffect(() => () => flush(), []);
  return {
    value: typed ?? saved,
    onChange: ({ target }: { target: { value: string } }) => {
      waiting.current = target.value;
      setTyped(target.value);
    },
    onBlur: () => { save(); setTyped(null); },
  };
}
