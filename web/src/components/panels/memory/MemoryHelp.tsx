import { useState } from "react";
import { useT } from "../../../i18n";
import { Drawer, HelpButton } from "../../ui/Drawer";
import { label } from "./labels";
import { KINDS, TIERS, type MemoryKind } from "./types";

const MEMORY_KINDS: MemoryKind[] = ["facts", "episodes", "commitments"];

/** What the kinds of fact are, and the three ways one reaches the agent. */
export function KindsDrawer({ onClose }: { onClose: () => void }) {
  const tr = useT();
  return <Drawer title={tr("web.memory.help.kinds")} onClose={onClose}>
    <section className="mem-help">
      <h3>{tr("web.memory.help.five")}</h3>
      <p>{tr("web.memory.help.five_hint")}</p>
      <dl>{KINDS.map((kind) => <div key={kind}>
        <dt><span className="mem-kind" data-kind={kind}>{label(tr, "web.memory.kind", kind)}</span></dt>
        <dd>{tr(`web.memory.kind.${kind}_hint`)}</dd>
      </div>)}</dl>
    </section>
    <section className="mem-help">
      <h3>{tr("web.memory.fact.reaches")}</h3>
      <p>{tr("web.memory.help.tiers_hint")}</p>
      <dl>{TIERS.map((tier) => <div key={tier}>
        <dt>{tr(`web.memory.tier.${tier}`)}</dt><dd>{tr(`web.memory.tier.${tier}_hint`)}</dd>
      </div>)}</dl>
    </section>
  </Drawer>;
}

/** The "?" beside the title of the memory settings. */
export function MemoryHelp() {
  const tr = useT();
  const [open, setOpen] = useState<"" | "memory" | "kinds">("");
  const close = () => setOpen("");
  return <>
    <HelpButton label={tr("web.memory.help")} onClick={() => setOpen("memory")} />
    {open === "memory" && <Drawer title={tr("web.memory.help")} onClose={close}>
      {MEMORY_KINDS.map((kind) => <section key={kind} className="mem-help">
        <h3>{tr(`web.memory.tab.${kind}`)}</h3>
        <dl>
          <div><dt>{tr("web.memory.when.what")}</dt><dd>{tr(`web.memory.kinds.${kind}`)}</dd></div>
          <div><dt>{tr("web.memory.when.saved")}</dt><dd>{tr(`web.memory.when.${kind}.saved`)}</dd></div>
          <div><dt>{tr("web.memory.when.used")}</dt><dd>{tr(`web.memory.when.${kind}.used`)}</dd></div>
        </dl>
      </section>)}
      <p className="hint">{tr("web.memory.help.yours")}</p>
      <button type="button" className="text-button" onClick={() => setOpen("kinds")}>{tr("web.memory.help.kinds_link")}</button>
    </Drawer>}
    {open === "kinds" && <KindsDrawer onClose={close} />}
  </>;
}
