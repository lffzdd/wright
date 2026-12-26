import { useEffect, useState } from "react";

/** Short status message shown in a bottom toast; clears itself after `ms`. */
export function useToast(ms = 2000): [string, (message: string) => void] {
  const [message, setMessage] = useState("");
  useEffect(() => {
    if (!message) return;
    const timer = window.setTimeout(() => setMessage(""), ms);
    return () => window.clearTimeout(timer);
  }, [message, ms]);
  return [message, setMessage];
}
