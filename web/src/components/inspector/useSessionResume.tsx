import { useEffect, useEffectEvent, useState, type ReactNode } from "react";
import { useT } from "../../i18n";

/**
 * A saved session has no running part. A panel that needs one (`needed`) resumes the session;
 * meanwhile, or when that fails, this is what the panel shows. Null when it cannot be resumed.
 */
export function useSessionResume(needed: boolean, onResume?: () => Promise<unknown>): ReactNode {
  const tr = useT();
  const [error, setError] = useState("");
  const [attempt, setAttempt] = useState(0);
  // The parent rebuilds `onResume` on every render; only a new need or a retry resumes again.
  const resume = useEffectEvent(() => {
    if (!onResume) return;
    setError("");
    onResume().catch((reason) => setError(reason instanceof Error ? reason.message : String(reason)));
  });
  useEffect(() => { if (needed) resume(); }, [needed, attempt]);
  if (!onResume) return null;
  if (!error) return <p className="hint" role="status">{tr("web.resuming_session")}</p>;
  return <><p className="form-error" role="alert">{error}</p>
    <button type="button" className="text-button" onClick={() => setAttempt((value) => value + 1)}>
      {tr("web.retry")}</button></>;
}
