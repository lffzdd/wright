import { useState } from "react";
import { CaretDown, CaretRight, ShieldWarning } from "@phosphor-icons/react";
import { api } from "../../../api";
import { useT } from "../../../i18n";
import { HelpButton } from "../../ui/Drawer";
import { SegmentedControl } from "../../ui/SegmentedControl";
import { FactCard } from "./FactCard";
import { FactComposer } from "./FactComposer";
import { forgetFact } from "./factActions";
import { label, matches, plainText, relativeTime, spaceName } from "./labels";
import { KINDS, TIERS, type Change, type Fact, type FactKind, type RunAction, type Space, type Tier } from "./types";

type TierFilter = "all" | Tier;

export function FactsView({
  projectId, facts, changes, spaces, space, query, composing, onCloseComposer, onOpen, onExplain, run,
}: {
  projectId: string;
  facts: Fact[];
  changes: Change[];
  spaces: Space[];
  /** A space id, or "all". */
  space: string;
  query: string;
  composing: boolean;
  onCloseComposer: () => void;
  onOpen: (id: string) => void;
  /** Shows what the kinds and the three ways of use mean. */
  onExplain: () => void;
  run: RunAction;
}) {
  const tr = useT();
  const [tier, setTier] = useState<TierFilter>("all");
  const [kind, setKind] = useState<FactKind | null>(null);
  const found = facts.filter((fact) => (space === "all" || fact.space_id === space)
    && matches(query, fact.content, fact.why, ...fact.markers));
  const visible = found.filter((fact) => !kind || fact.kind === kind);
  const active = visible.filter((fact) => fact.status === "active");
  const waiting = found.filter((fact) => fact.status === "quarantined");
  const replaced = visible.filter((fact) => fact.status === "superseded");
  const count = (value: TierFilter) => value === "all" ? active.length : active.filter((fact) => fact.tier === value).length;
  const added = new Set(changes.filter((item) => item.actor === "extractor").map((item) => item.target_id));
  const filtered = Boolean(query.trim()) || space !== "all" || kind !== null;
  const groups = (tier === "all" ? TIERS : [tier])
    .map((value) => ({ value, items: active.filter((fact) => fact.tier === value) }))
    .filter((group) => group.items.length);

  return <div className="mem-view" role="tabpanel">
    {composing && <FactComposer projectId={projectId} spaces={spaces} run={run} onClose={onCloseComposer} />}
    {waiting.length > 0 && <Review projectId={projectId} facts={waiting} spaces={spaces} run={run} />}
    {facts.some((fact) => fact.status === "active") && <div className="mem-filters">
      <SegmentedControl ariaLabel={tr("web.memory.filter.tier")} value={tier} onChange={setTier}
        options={(["all", ...TIERS] as TierFilter[]).map((value) => ({
          value, ariaLabel: `${tr(`web.memory.tier.${value}`)} ${count(value)}`,
          label: <span className="mem-tier" data-tip={value === "all" ? undefined : tr(`web.memory.tier.${value}_hint`)}>
            {tr(`web.memory.tier.${value}`)}<span className="seg-n">{count(value)}</span>
          </span>,
        }))} />
      <div className="mem-legend" role="group" aria-label={tr("web.memory.filter.kind")}>
        {KINDS.map((value) => <button key={value} type="button" data-kind={value} aria-pressed={kind === value}
          data-tip={tr(`web.memory.kind.${value}_hint`)} onClick={() => setKind(kind === value ? null : value)}>
          <span className="mem-kind">{label(tr, "web.memory.kind", value)}</span>
        </button>)}
        <HelpButton label={tr("web.memory.help.kinds")} onClick={onExplain} />
      </div>
    </div>}

    {!groups.length && !composing && <Empty filtered={filtered || tier !== "all"} />}
    {groups.map(({ value, items }) => <section key={value} className="mem-group" aria-label={tr(`web.memory.tier.${value}`)}>
      <header className="mem-group-head"><h3 data-tip={tr(`web.memory.tier.${value}_hint`)}>{tr(`web.memory.tier.${value}`)}</h3></header>
      <ul className="mem-list">
        {items.map((fact) => <FactCard key={fact.id} projectId={projectId} fact={fact} added={added.has(fact.id)}
          spaces={spaces} run={run} onOpen={() => onOpen(fact.id)} />)}
      </ul>
    </section>)}
    {replaced.length > 0 && <Replaced facts={replaced} onOpen={onOpen} />}
  </div>;
}

function Empty({ filtered }: { filtered: boolean }) {
  const tr = useT();
  return <div className="mem-empty">
    <p className="mem-empty-title">{tr(filtered ? "web.memory.empty.no_match" : "web.memory.empty.facts")}</p>
    {!filtered && <p className="hint">{tr("web.memory.empty.facts_hint")}</p>}
  </div>;
}

/** Facts copied from tool output, which are not used until the reader keeps them. */
function Review({ projectId, facts, spaces, run }: {
  projectId: string; facts: Fact[]; spaces: Space[]; run: RunAction;
}) {
  const tr = useT();
  return <section className="mem-review" aria-labelledby="mem-review-title">
    <header>
      <ShieldWarning size={16} weight="fill" aria-hidden="true" />
      <div>
        <h3 id="mem-review-title">{tr("web.memory.review.title", { count: facts.length })}</h3>
        <p>{tr("web.memory.review.hint")}</p>
      </div>
    </header>
    <ul>
      {facts.map((fact) => <li key={fact.id}>
        <p className="mem-review-text">{fact.content}</p>
        <div className="mem-review-actions">
          <span className="mem-meta-text">{spaceName(tr, fact.space_id, spaces)} · {relativeTime(tr, fact.created_at)}</span>
          <button type="button" className="button" onClick={() => { void forgetFact(tr, projectId, fact, run); }}>{tr("web.memory.review.discard")}</button>
          <button type="button" className="button primary"
            onClick={() => { void run(() => api.confirmFact(projectId, fact.id)); }}>{tr("web.memory.review.keep")}</button>
        </div>
      </li>)}
    </ul>
  </section>;
}

function Replaced({ facts, onOpen }: { facts: Fact[]; onOpen: (id: string) => void }) {
  const tr = useT();
  const [open, setOpen] = useState(false);
  return <section className="mem-history">
    <button type="button" className="mem-disclosure" aria-expanded={open} onClick={() => setOpen(!open)}>
      {open ? <CaretDown size={12} /> : <CaretRight size={12} />}
      {tr("web.memory.history.toggle", { count: facts.length })}
    </button>
    {open && <ul className="mem-list muted">
      {facts.map((fact) => <li key={fact.id} className="mem-item">
        <button type="button" className="mem-item-body" onClick={() => onOpen(fact.id)}>
          <p className="mem-item-text struck">{plainText(fact.content)}</p>
          <div className="mem-item-meta"><span>{relativeTime(tr, fact.valid_to || fact.updated_at)}</span></div>
        </button>
      </li>)}
    </ul>}
  </section>;
}
