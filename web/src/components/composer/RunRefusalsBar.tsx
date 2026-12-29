import { Check, ShieldWarning, X } from "@phosphor-icons/react";
import { useState } from "react";
import { useRunRefusals } from "../../app/useRunRefusals";
import { isRun } from "../../app/useRunOnScreen";
import type { ScheduledRuns } from "../../app/useScheduledRuns";
import { useT } from "../../i18n";
import type { RunRefusal } from "../../types";

type Props = { runId: string; projectId: string; runs: ScheduledRuns; onError: (error: unknown) => void };

function Refusal({ item, busy, onAllow }: { item: RunRefusal; busy: string; onAllow: () => void }) {
  const tr = useT();
  const state = () => {
    if (item.why) return <span>{tr(`web.refused.why_${item.why}`)}</span>;
    if (item.allowed) return <span className="refused-ok" title={tr("web.refused.allow_hint")}><Check size={13} />{tr("web.refused.allowed")}</span>;
    return <button type="button" className="button" disabled={Boolean(busy)} onClick={onAllow}
      data-tip={tr("web.refused.allow_hint")}
      aria-label={`${tr("web.refused.allow")}: ${tr(`web.refused.${item.kind}`)} ${item.target}`}>
      {tr("web.refused.allow")}</button>;
  };
  return <li><span>{tr(`web.refused.${item.kind}`)}</span><code>{item.target}</code>{state()}</li>;
}

function Bar({ runId, projectId, runs, onError }: Props) {
  const tr = useT();
  const [closed, setClosed] = useState(false);
  const { items, busy, running, allow, again, over, openNewest } = useRunRefusals(runId, projectId, runs, onError);
  if (closed || over || !items.length) return null;
  const title = tr("web.refused.title", { count: items.length });
  return <section className="run-refused" aria-label={title}>
    <header>
      <ShieldWarning size={15} aria-hidden="true" /><h3>{title}</h3>
      {openNewest && <button type="button" className="text-button" onClick={() => { void openNewest(); }}>
        {tr("web.refused.open_new")}</button>}
      {again && <button type="button" className="button primary" disabled={running} onClick={() => { void again(); }}>
        {tr(running ? "web.refused.rerunning" : "web.refused.rerun")}</button>}
      <button type="button" className="icon-button" aria-label={tr("web.refused.close")}
        onClick={() => setClosed(true)}><X size={12} /></button>
    </header>
    <ul>{items.map((item) => <Refusal key={item.id} item={item} busy={busy}
      onAllow={() => { void allow(item.id); }} />)}</ul>
  </section>;
}

/** Above the composer in the conversation of a scheduled run, where nobody was there to ask. */
export function RunRefusalsBar(props: Props) {
  if (!props.projectId || !isRun(props.runId)) return null;
  return <Bar key={props.runId} {...props} />;
}
