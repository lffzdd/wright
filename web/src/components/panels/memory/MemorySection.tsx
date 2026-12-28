import { useLayoutEffect, useRef, useState, type ReactNode } from "react";
import { Brain, ClockCounterClockwise, MagnifyingGlass, Plus, X } from "@phosphor-icons/react";
import { useT } from "../../../i18n";
import { isImeComposing } from "../../ui/keyboard";
import { Select } from "../../ui/Select";
import { EmptyState, Tabs } from "../capability";
import { PageNotice } from "../shared";
import { ChangesDrawer } from "./ChangesDrawer";
import { CommitmentDetail } from "./CommitmentDetail";
import { CommitmentsView } from "./CommitmentsView";
import { EpisodeDetail } from "./EpisodeDetail";
import { EpisodesView } from "./EpisodesView";
import { FactDetail } from "./FactDetail";
import { FactsView } from "./FactsView";
import { spaceName } from "./labels";
import { KindsDrawer } from "./MemoryHelp";
import type { MemorySnapshot, MemoryTab, OpenMemory, RunAction, Space } from "./types";
import { useMemory } from "./useMemory";

function isThere(data: MemorySnapshot, { kind, id }: OpenMemory): boolean {
  return data[kind].some((item: { id: string }) => item.id === id);
}

/** Everything the agent remembers, and the choices about remembering, in the settings window. */
export function MemorySection({ projectId, options, note = "", openSession }: {
  projectId: string | null;
  options: ReactNode[];
  /** Said above everything else, such as that memory is off. */
  note?: string;
  openSession?: (id: string) => void;
}) {
  const tr = useT();
  const { data, notice, run } = useMemory(projectId);
  const [chosen, setTab] = useState<MemoryTab>("facts");
  const tab = chosen === "options" && !options.length ? "facts" : chosen;
  const [query, setQuery] = useState("");
  const [space, setSpace] = useState("all");
  const [composing, setComposing] = useState(false);
  const [drawer, setDrawer] = useState<"" | "changes" | "kinds">("");
  const page = usePage();
  const open = page.open && data && isThere(data, page.open) ? page.open : null;

  const facts = data?.facts ?? [];
  const spaces = (data?.spaces ?? []).filter((item) => facts.some((fact) => fact.space_id === item.id));
  const shownSpace = spaces.some((item) => item.id === space) ? space : "all";
  const waiting = facts.filter((item) => item.status === "quarantined").length;
  const canAdd = data && !composing && (tab === "facts" || tab === "commitments");
  const listProps = { projectId: projectId ?? "", query, composing, onCloseComposer: () => setComposing(false), run };
  const view = () => {
    if (tab === "options") return <div className="mem-options">{options}</div>;
    if (!projectId) return <EmptyState icon={<Brain size={22} />} title={tr("web.panel.no_project")}>{tr("web.panel.needs_workspace")}</EmptyState>;
    if (!data) return null;
    const openItem = (id: string) => page.go({ kind: tab, id });
    if (tab === "episodes") return <EpisodesView episodes={data.episodes} query={query} onOpen={openItem} />;
    if (tab === "commitments") return <CommitmentsView {...listProps} commitments={data.commitments} onOpen={openItem} />;
    return <FactsView {...listProps} facts={facts} changes={data.changes} spaces={data.spaces} space={shownSpace}
      onOpen={openItem} onExplain={() => setDrawer("kinds")} />;
  };

  return <div className="mem" ref={page.ref}>
    <div hidden={Boolean(open)}>
      {note && <p className="mem-note">{note}</p>}
      <div className="mem-top">
        <Tabs label={tr("web.memory")} value={tab} onChange={(next) => { setTab(next); setComposing(false); }} tabs={[
          { value: "facts", label: waiting ? tr("web.memory.tab.facts_pending", { count: waiting }) : tr("web.memory.tab.facts"),
            count: data ? facts.filter((item) => item.status === "active").length : undefined },
          { value: "episodes", label: tr("web.memory.tab.episodes"), count: data?.episodes.length },
          { value: "commitments", label: tr("web.memory.tab.commitments"),
            count: data?.commitments.filter((item) => item.status === "open").length },
          ...(options.length ? [{ value: "options" as const, label: tr("web.memory.tab.options") }] : []),
        ]} />
        {data && <button type="button" className="button" onClick={() => setDrawer("changes")}>
          <ClockCounterClockwise size={13} />{tr("web.memory.changes")}</button>}
        {canAdd && <button type="button" className="button primary" onClick={() => setComposing(true)}>
          <Plus size={12} weight="bold" />{tr(tab === "facts" ? "web.memory.new_fact" : "web.memory.new_commitment")}</button>}
      </div>
      <PageNotice notice={notice} />
      {data && tab !== "options" && <div className="mem-toolbar">
        <SearchBox label={tr(`web.memory.search.${tab}`, { count: data.episodes.length })} value={query} onChange={setQuery} />
        {tab === "facts" && spaces.length > 1 && <SpaceFilter spaces={spaces} value={shownSpace} onChange={setSpace} />}
      </div>}
      {view()}
    </div>
    {open && data && projectId && <Detail key={open.id} open={open} projectId={projectId} data={data} run={run}
      onBack={page.back} onOpen={page.go} openSession={openSession} />}
    {drawer === "kinds" && <KindsDrawer onClose={() => setDrawer("")} />}
    {drawer === "changes" && data && projectId && <ChangesDrawer projectId={projectId} data={data} run={run} onClose={() => setDrawer("")}
      onOpen={(target) => { setDrawer(""); page.go(target); }} />}
  </div>;
}

/** Which memory is open. The list stays as it was behind it, and coming back returns to the same place. */
function usePage() {
  const ref = useRef<HTMLDivElement>(null);
  const [open, setOpen] = useState<OpenMemory | null>(null);
  const before = useRef<{ top: number; focus: Element | null }>({ top: 0, focus: null });
  const scroller = () => ref.current?.closest(".set-body");
  const go = (next: OpenMemory) => {
    if (!open) before.current = { top: scroller()?.scrollTop ?? 0, focus: document.activeElement };
    setOpen(next);
  };
  useLayoutEffect(() => {
    const box = ref.current?.closest(".set-body");
    if (box) box.scrollTop = open ? 0 : before.current.top;
    if (!open && before.current.focus instanceof HTMLElement) before.current.focus.focus({ preventScroll: true });
  }, [open]);
  return { ref, open, go, back: () => setOpen(null) };
}

function Detail({ open, projectId, data, run, onBack, onOpen, openSession }: {
  open: OpenMemory; projectId: string; data: MemorySnapshot; run: RunAction;
  onBack: () => void; onOpen: (target: OpenMemory) => void; openSession?: (id: string) => void;
}) {
  const shared = { projectId, data, run, onBack };
  if (open.kind === "episodes") {
    const episode = data.episodes.find((item) => item.id === open.id);
    return episode ? <EpisodeDetail {...shared} episode={episode} openSession={openSession} /> : null;
  }
  if (open.kind === "commitments") {
    const item = data.commitments.find((entry) => entry.id === open.id);
    return item ? <CommitmentDetail {...shared} item={item} /> : null;
  }
  const fact = data.facts.find((item) => item.id === open.id);
  return fact ? <FactDetail {...shared} fact={fact} openSession={openSession} onOpenFact={(id) => onOpen({ kind: "facts", id })} /> : null;
}

function SearchBox({ label, value, onChange }: { label: string; value: string; onChange: (value: string) => void }) {
  const tr = useT();
  return <label className="mem-search">
    <MagnifyingGlass size={14} aria-hidden="true" />
    <input type="search" aria-label={label} placeholder={label} value={value} onChange={(event) => onChange(event.target.value)}
      onKeyDown={(event) => {
        if (isImeComposing(event) || event.key !== "Escape" || !value) return;
        event.preventDefault();
        event.stopPropagation();
        onChange("");
      }} />
    {value && <button type="button" className="mem-search-clear" aria-label={tr("web.memory.search_clear")}
      onClick={() => onChange("")}><X size={12} /></button>}
  </label>;
}

function SpaceFilter({ spaces, value, onChange }: {
  spaces: Space[]; value: string; onChange: (value: string) => void;
}) {
  const tr = useT();
  return <Select className="field-select mem-space-filter" align="end" ariaLabel={tr("web.memory.filter.space")} value={value} onChange={onChange}
    options={[{ value: "all", label: tr("web.memory.filter.all_spaces") },
      ...spaces.map((item) => ({ value: item.id, label: spaceName(tr, item.id, spaces) }))]} />;
}
