import { useState, type ReactNode } from "react";
import { Brain, ClockCounterClockwise, Plus } from "@phosphor-icons/react";
import { useT } from "../../../i18n";
import { SearchBox } from "../../ui/SearchBox";
import { Select } from "../../ui/Select";
import { useSubPage } from "../../ui/SubPage";
import { EmptyState, Tabs } from "../capability";
import { PageNotice } from "../shared";
import { ChangesDrawer } from "./ChangesDrawer";
import { EpisodeDetail } from "./EpisodeDetail";
import { EpisodesView } from "./EpisodesView";
import { FactDetail } from "./FactDetail";
import { FactsView } from "./FactsView";
import { spaceName } from "./labels";
import { KindsDrawer } from "./MemoryHelp";
import { MatterDetail } from "./MatterDetail";
import { MattersView } from "./MattersView";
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
  note?: ReactNode;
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
  const page = useSubPage<OpenMemory>();
  const open = page.open && data && isThere(data, page.open) ? page.open : null;

  const facts = data?.facts ?? [];
  const spaces = (data?.spaces ?? []).filter((item) => facts.some((fact) => fact.space_id === item.id));
  const shownSpace = spaces.some((item) => item.id === space) ? space : "all";
  const waiting = facts.filter((item) => item.status === "quarantined").length;
  const canAdd = data && !composing && tab === "facts";
  const listProps = { projectId: projectId ?? "", query, composing, onCloseComposer: () => setComposing(false), run };
  const view = () => {
    if (tab === "options") return <div className="mem-options">{options}</div>;
    if (!projectId) return <EmptyState icon={<Brain size={22} />} title={tr("web.panel.no_project")}>{tr("web.panel.needs_workspace")}</EmptyState>;
    if (!data) return null;
    const openItem = (id: string) => page.go({ kind: tab, id });
    if (tab === "matters") return <MattersView projectId={projectId} matters={data.matters} spaces={data.spaces} query={query} run={run} onOpen={openItem} />;
    if (tab === "episodes") return <EpisodesView episodes={data.episodes} query={query} onOpen={openItem} />;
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
          { value: "matters", label: tr("web.memory.tab.matters"), count: data?.matters.filter((item) => item.status === "open").length },
          { value: "episodes", label: tr("web.memory.tab.episodes"), count: data?.episodes.length },
          ...(options.length ? [{ value: "options" as const, label: tr("web.memory.tab.options") }] : []),
        ]} />
        {data && <button type="button" className="icon-button" aria-label={tr("web.memory.changes")} data-tip={tr("web.memory.changes")}
          onClick={() => setDrawer("changes")}><ClockCounterClockwise size={15} /></button>}
        {canAdd && <button type="button" className="button primary" onClick={() => setComposing(true)}>
          <Plus size={12} weight="bold" />{tr("web.memory.new_fact")}</button>}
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

function Detail({ open, projectId, data, run, onBack, onOpen, openSession }: {
  open: OpenMemory; projectId: string; data: MemorySnapshot; run: RunAction;
  onBack: () => void; onOpen: (target: OpenMemory) => void; openSession?: (id: string) => void;
}) {
  const shared = { projectId, data, run, onBack };
  if (open.kind === "episodes") {
    const episode = data.episodes.find((item) => item.id === open.id);
    return episode ? <EpisodeDetail {...shared} episode={episode} openSession={openSession} /> : null;
  }
  if (open.kind === "matters") {
    const matter = data.matters.find((item) => item.id === open.id);
    return matter ? <MatterDetail {...shared} matter={matter} /> : null;
  }
  const fact = data.facts.find((item) => item.id === open.id);
  return fact ? <FactDetail {...shared} fact={fact} openSession={openSession} onOpenFact={(id) => onOpen({ kind: "facts", id })} /> : null;
}

function SpaceFilter({ spaces, value, onChange }: {
  spaces: Space[]; value: string; onChange: (value: string) => void;
}) {
  const tr = useT();
  return <Select className="field-select mem-space-filter" align="end" ariaLabel={tr("web.memory.filter.space")} value={value} onChange={onChange}
    options={[{ value: "all", label: tr("web.memory.filter.all_spaces") },
      ...spaces.map((item) => ({ value: item.id, label: spaceName(tr, item.id, spaces) }))]} />;
}
