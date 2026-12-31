import { Check, Copy, Warning } from "@phosphor-icons/react";
import { useEffect } from "react";
import { json } from "../api";
import { openCommand, signedOutText } from "../app/signedOut";
import { useCopyFeedback } from "../app/useCopyFeedback";
import { useT } from "../i18n";

const LOOK_MS = 2000;

/** The page could not load. Signed out, it says how to come back, and loads by itself once that is done. */
export function StartFailed({ reason }: { reason: string }) {
  const tr = useT();
  if (reason === signedOutText()) return <SignedOut />;
  return <main className="fatal"><Warning size={28} /><h1>{tr("web.fatal_title")}</h1><p>{reason}</p>
    <button className="button primary" onClick={() => location.reload()}>{tr("web.reload")}</button></main>;
}

function SignedOut() {
  const tr = useT();
  const { copied, copy } = useCopyFeedback();
  const command = openCommand();
  useEffect(() => {
    const timer = window.setInterval(() => {
      json("/api/v1/project").then(() => location.reload()).catch(() => undefined);
    }, LOOK_MS);
    return () => window.clearInterval(timer);
  }, []);
  return <main className="fatal"><h1>{tr("web.signed_out_title")}</h1><p>{tr("web.signed_out_how")}</p>
    <button className="button signed-out-command" title={tr("web.copy")} onClick={() => copy(command)}>
      <code>{command}</code>{copied ? <Check size={14} /> : <Copy size={14} />}
    </button>
    <p className="signed-out-other">{tr("web.signed_out_other")}</p></main>;
}
