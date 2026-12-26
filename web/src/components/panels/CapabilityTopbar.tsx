import { ArrowLeft } from "@phosphor-icons/react";
import type { ReactNode } from "react";
import { useT } from "../../i18n";

/** Unified 52px top bar for capability pages, matching ConversationHeader height and return flow. */
export function CapabilityTopbar({ railToggle, sessionTitle, onBack }: {
  railToggle: ReactNode;
  sessionTitle?: string;
  onBack: () => void;
}) {
  const tr = useT();
  const label = tr("web.panel.back_to_chat");
  return <header className="conversation-head topbar cap-topbar">
    {railToggle}
    <button type="button" className="text-button cap-back-button" onClick={onBack}
      title={sessionTitle ? tr("web.panel.back_to_session", { title: sessionTitle }) : label}>
      <ArrowLeft size={14} aria-hidden="true" />
      <span>{label}</span>
    </button>
    {sessionTitle && <>
      <span className="cap-topbar-sep" aria-hidden="true">/</span>
      <span className="cap-topbar-session" title={sessionTitle}>{sessionTitle}</span>
    </>}
  </header>;
}
