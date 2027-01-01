import { Warning, X } from "@phosphor-icons/react";
import { useEffect, useEffectEvent } from "react";
import { useT } from "../../i18n";

/** Long enough to read what went wrong. */
const ERROR_MS = 10_000;

/** The one message over the page: what went wrong, or else what was just done. */
export function Toasts({ error, done, onDismiss }: { error: string; done: string; onDismiss: () => void }) {
  const tr = useT();
  const leave = useEffectEvent(onDismiss);
  useEffect(() => {
    if (!error) return undefined;
    const timer = window.setTimeout(leave, ERROR_MS);
    return () => window.clearTimeout(timer);
  }, [error]);
  if (error) return <div className="toast" role="alert"><Warning size={16} /><span>{error}</span>
    <button className="icon-button" onClick={onDismiss} aria-label={tr("web.dismiss")}><X size={14} /></button></div>;
  return done ? <div className="toast" role="status"><span>{done}</span></div> : null;
}
