import { ArrowLeft } from "@phosphor-icons/react";
import { useState, type ReactNode } from "react";
import type { useDrafts } from "../../app/useDrafts";
import { DEFAULT_WORK, type Works } from "../../app/useWorks";
import { useT } from "../../i18n";
import type { Work, WorkPatch } from "../../types";
import { buildComposerModelMenu, modelTriggerLeading } from "../composer/buildModelMenu";
import { BlocksSection } from "../panels/settings/blocks/BlocksSection";
import type { ScheduleStart } from "../panels/ScheduleForm";
import { useBlocks, type BlocksState } from "../panels/settings/blocks/useBlocks";
import { useReloadOnChange } from "../panels/settings/resources";
import type { SectionId } from "../panels/settings/entries";
import type { Run } from "../panels/settings/useRuntimeSettings";
import type { SideSettings } from "../side/sideContext";
import { readClock } from "../panels/trigger";
import { Icon } from "../ui/Icon";
import type { MenuEntry } from "../ui/Menu";
import { Select } from "../ui/Select";
import { DraftNotes } from "./DraftNotes";
import { TryPane } from "./TryPane";
import { WorkIcon } from "./WorkIcon";
import { WorkMenu } from "./WorkMenu";
import { boardOf, fromBoard, WorkBricksContext } from "./workBricks";
import { WorkSchedules } from "./WorkSchedules";
import { InstructionsBrick, StartersEditor, WorkCard } from "./WorkCard";

export type WorkbenchHost = {
  works: Works;
  drafts: ReturnType<typeof useDrafts>;
  settings: SideSettings;
  /** What new conversations answer with. */
  defaultModel: string;
  railToggle: ReactNode;
  /** What a block needs may have been set up there. */
  settingsShown: boolean;
  /** Back to all of them. */
  onManage: () => void;
  openSection: (section: SectionId) => void;
  onStart: (id: string) => void;
  openSession: (sessionId: string) => Promise<void>;
  onError: (error: unknown) => void;
};

/** The first schedule of a work that a model put together, as far as its draft says. */
const firstTime = (work: Work, cron = ""): ScheduleStart => ({
  name: work.name, prompt: work.starters[0]?.prompt ?? "",
  trigger: { type: "cron", cron: readClock(cron) ? cron : "0 9 * * *" },
});

/** Where a work is put together: what it is made of on the left, a conversation with it on the right. */
export function Workbench({
  works, drafts, settings, defaultModel, railToggle, settingsShown, onManage,
  openSection, onStart, openSession, onError,
}: WorkbenchHost) {
  const tr = useT();
  const work = works.find(works.editing) ?? works.works[0];
  /** The work whose form for a time was asked for, and how often. */
  const [timing, setTiming] = useState({ id: "", times: 0 });
  const own = work.id !== DEFAULT_WORK;
  const save = (values: WorkPatch) => { void works.save(work.id, values); };
  const run: Run = async (task) => {
    try { return await task(); } catch (error) { onError(error); return undefined; }
  };
  const inSettings = useBlocks(settings.projectId, run, () => undefined);
  const { view } = inSettings;
  useReloadOnChange(settingsShown, inSettings.reload);
  const others = works.works.filter(({ id }) => id !== work.id && id !== DEFAULT_WORK);
  const board = view && boardOf(view, work, others);
  // A work has its own set, whatever the settings say; what its bricks weigh is the same.
  const blocks = own ? {
    ...inSettings,
    view: board,
    choose: async (on: string[]) => save(fromBoard(board?.on ?? [], on)),
  } : inSettings;
  const choices = {
    projectId: settings.projectId,
    knowledge: { chosen: work.knowledge, choose: (knowledge: string[]) => save({ knowledge }) },
    servers: { chosen: work.servers, choose: (servers: string[]) => save({ servers }) },
    skills: { chosen: work.skills, choose: (skills: string[]) => save({ skills }) },
  };
  const untouched = !work.builtin && !work.blocks?.length && !work.works.length && !works.drafts.of(work.id);
  const head = own && <>
    <InstructionsBrick key={work.id} work={work} save={save} drafting={works.drafts.busy(work.id)}
      onDraft={untouched ? (wish) => { void works.drafts.make(work, wish, settings.projectId); } : undefined} />
    <ModelBrick work={work} settings={settings} onModel={(model) => save({ model })} />
  </>;
  return <main className="conversation workbench">
    <header className="conversation-head topbar">
      {railToggle}
      <button type="button" className="text-button cap-back-button" onClick={onManage}>
        <ArrowLeft size={14} aria-hidden="true" /><span>{tr("web.works")}</span></button>
      <span className="cap-topbar-sep" aria-hidden="true">/</span>
      <div className="task-heading crumbs"><h1>{work.name}</h1></div>
      {own && <span className="hint" role="status" data-tip={tr("web.work.autosave")}>
        {tr(works.saving ? "web.work.saving" : "web.work.saved")}</span>}
      <span className="spacer" />
      <WorkMenu work={work} works={works} onEdit={works.edit} onError={onError} onGone={onManage}
        extra={own ? [] : defaultEntries(tr, inSettings, Boolean(settings.projectId))} />
      <button type="button" className="button primary" onClick={() => onStart(work.id)}>{tr("web.work.use")}</button>
    </header>
    <div className="workbench-body">
      <div className="work-build">
        {own ? <WorkCard work={work} save={save} /> : <DefaultCard work={work} here={view?.source === "project"} />}
        {own && <DraftNotes work={work} drafts={works.drafts} openSection={openSection}
          onSchedule={settings.projectId ? () => setTiming({ id: work.id, times: timing.times + 1 }) : undefined} />}
        <WorkBricksContext value={{ works: others, open: works.edit, choices: own ? choices : undefined }}>
          <BlocksSection blocks={blocks} openSection={openSection} head={head} />
        </WorkBricksContext>
        {own && <StartersEditor key={`${work.id}-${Boolean(works.drafts.of(work.id))}`} work={work} save={save} />}
        {own && <WorkSchedules key={`${work.id}-${timing.times}`} work={work}
          adding={timing.id === work.id ? firstTime(work, works.drafts.of(work.id)?.draft.cron) : undefined}
          projectId={settings.projectId} openSession={openSession} onError={onError} />}
      </div>
      <TryPane work={work} drafts={drafts} settings={settings} model={work.model || defaultModel} />
    </div>
  </main>;
}

/** The default has a name of its own, and no more than that to change besides its blocks. */
function DefaultCard({ work, here }: { work: Work; here: boolean }) {
  const tr = useT();
  return <div className="work-card work-card-top">
    <WorkIcon work={work} size="large" />
    <div className="work-default"><h2>{work.name}{here && <span className="tag">{tr("web.blocks.project_only")}</span>}</h2>
      <p className="hint">{tr("web.work.default_note")}</p></div>
  </div>;
}

/** What only the default can do: be another one in this project, and have everything on again. */
function defaultEntries(tr: ReturnType<typeof useT>, blocks: BlocksState, hasProject: boolean): MenuEntry[] {
  const { view } = blocks;
  if (!view || view.locked) return [];
  const here = view.source === "project";
  return [
    ...(view.preset === "all" ? [] : [{ label: tr("web.blocks.reset"), icon: <Icon name="retry" size={14} />,
      onSelect: () => { void blocks.reset(); } }]),
    ...(hasProject ? ["separator" as const, { label: tr("web.blocks.project_only"), on: here,
      onSelect: () => { void (here ? blocks.leaveProject() : blocks.choose(view.on, "project")); } }] : []),
  ];
}

function ModelBrick({ work, settings, onModel }: {
  work: Work; settings: SideSettings; onModel: (model: string) => void;
}) {
  const tr = useT();
  const follow = tr("web.work.model_follow");
  const items: MenuEntry[] = [
    { label: follow, checked: !work.model, onSelect: () => onModel("") },
    ...buildComposerModelMenu(settings.models, work.model, settings.modelOverview, tr, onModel),
  ];
  return <Select className="select brick model-brick" ariaLabel={tr("web.block.model")} value={work.model || follow}
    leading={modelTriggerLeading(settings.modelOverview, work.model) ?? <Icon name="sparkle" size={14} />} wide menuItems={items}
    onChange={onModel} title={tr("web.block.model")} />;
}
