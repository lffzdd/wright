import { useEffect, useEffectEvent, useState } from "react";
import { messageOf } from "../resources";

/** What `load` gives, asked for again when `key` changes. */
export function useLoaded<T>(key: string, load: () => Promise<T>): { value: T | null; error: string } {
  const [found, setFound] = useState<{ key: string; value: T | null; error: string }>({ key, value: null, error: "" });
  const ask = useEffectEvent(load);
  useEffect(() => {
    let current = true;
    ask().then(
      (value) => { if (current) setFound({ key, value, error: "" }); },
      (reason) => { if (current) setFound({ key, value: null, error: messageOf(reason) }); },
    );
    return () => { current = false; };
  }, [key]);
  return found.key === key ? found : { value: null, error: "" };
}
