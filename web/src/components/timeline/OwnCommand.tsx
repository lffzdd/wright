import { useEffect, useRef } from "react";
import { useT } from "../../i18n";
import type { TimelineItem } from "../../types";
import { copyText } from "../../app/browser";
import { Icon } from "../ui/Icon";

/** A shell command the person ran with `!`, with its output. */
export function OwnCommand({ item }: { item: TimelineItem }) {
  const tr = useT();
  const box = useRef<HTMLPreElement>(null);
  const running = item.status === "running";
  const output = item.output ?? "";
  // The end is what matters: what just arrived, or how the command ended.
  useEffect(() => {
    if (box.current) box.current.scrollTop = box.current.scrollHeight;
  }, [output]);
  const outcome = () => {
    if (running) return tr("web.own_command.running");
    if (item.status === "stopped") return tr("web.own_command.stopped");
    return item.exit_code ? tr("web.own_command.exit", { code: item.exit_code }) : "";
  };
  return <section className={`own-command ${item.status ?? ""}`} aria-label={tr("web.own_command.label")}>
    <header>
      <span className="own-command-mark" aria-hidden="true">!</span>
      <code title={item.command}>{item.command}</code>
      <span className="own-command-outcome" role="status">{outcome()}</span>
      {output && !running && <button type="button" className="icon-button" aria-label={tr("web.own_command.copy")}
        title={tr("web.own_command.copy")} onClick={() => { copyText(output).catch(() => undefined); }}>
        <Icon name="copy" size={12} /></button>}
    </header>
    {output && <pre ref={box} tabIndex={0}>{output}</pre>}
    {!running && !output && !item.exit_code && item.status !== "stopped"
      && <p className="hint">{tr("web.own_command.silent")}</p>}
    {item.note && <p className="hint">{item.note}</p>}
  </section>;
}
