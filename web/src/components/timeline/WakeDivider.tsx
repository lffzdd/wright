import { BellRinging } from "@phosphor-icons/react";
import { useT } from "../../i18n";

const LABELS: Record<string, string> = {
  agent: "web.wake.agent", command: "web.wake.command", hook: "web.wake.hook", loop: "web.wake.loop",
  goal: "web.wake.goal",
};

/** Marks where Wright went on by itself, and says why. */
export function WakeDivider({ name = "", text }: { name?: string; text?: string }) {
  const tr = useT();
  return <p className="wake-divider">
    <BellRinging size={12} aria-hidden="true" />
    <span>{tr(LABELS[name] ?? "web.wake.other")}</span>
    {text && <code title={text}>{text}</code>}
  </p>;
}
