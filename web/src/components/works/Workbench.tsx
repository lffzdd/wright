import { ArrowLeft } from "@phosphor-icons/react";
import { useState, type ReactNode } from "react";
import type { useDrafts } from "../../app/useDrafts";
import { DEFAULT_WORK } from "../../app/useWorkEditor";
import type { Works } from "../../app/useWorks";
import { useT } from "../../i18n";
import type { Work, WorkPatch } from "../../types";
import { buildComposerModelMenu, modelTriggerLeading } from "../composer/buildModelMenu";
import { BlocksSection } from "../panels/settings/blocks/BlocksSection";
import type { ScheduleStart } from "../panels/ScheduleForm";
import { useBlocks, type BlocksState } from "../panels/settings/blocks/useBlocks";
import { useReloadOnChange } from "../panels/settings/resources";
import type { Place } from "../panels/settings/entries";
import type { Run } from "../panels/settings/useRuntimeSettings";
import type { SideSettings } from "../side/sideContext";
import { together } from "../../blocks";
import { readClock } from "../panels/trigger";
import { Icon } from "../ui/Icon";
import type { MenuEntry } from "../ui/Menu";
import { Select } from "../ui/Select";
import { DraftNotes } from "./DraftNotes";
import { InstructionsDrawer } from "./InstructionsDrawer";
import { TryPane } from "./TryPane";
import { WorkIcon } from "./WorkIcon";
import { WorkMenu } from "./WorkMenu";
import { boardOf, fromBoard, weighed, WorkBricksContext } from "./workBricks";
import { WorkSchedules } from "./WorkSchedules";
import { StartersEditor } from "./StartersEditor";
import { WishBox, WorkCard } from "./WorkCard";
import { Tag } from "../ui/Tag";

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
  openSection: (section: Place) => void;
  onStart: (id: string) => void;
  onEdit?: (id: string) => void;
  openSession: (sessionId: string) => Promise<void>;
  onError: (error: unknown) => void;
};

const SAVE_KEY = /Mac|iPhone|iPad/.test(navigator.platform) ? "⌘S" : "Ctrl+S";

/** The first schedule of a work that a model put together, as far as its draft says. */
const firstTime = (work: Work, cron = ""): ScheduleStart => ({
  name: work.name, prompt: work.starters[0]?.prompt ?? "",
  trigger: { type: "cron", cron: readClock(cron) ? cron : "0 9 * * *" },
});

/** Where a work is put together: what it is made of on the left, a conversation with it on the right. */
export function Workbench({
  works, drafts, settings, defaultModel, railToggle, settingsShown, onManage,
  openSection, onStart, onEdit, openSession, onError,
}: WorkbenchHost) {
  const tr = useT();
  const { editor } = works;
  const { work } = editor;
  /** The work whose form for a time was asked for, and how often. */
  const [timing, setTiming] = useState({ id: "", times: 0 });
  /** How often the changes were given up: fields begin anew then. */
  const [dropped, setDropped] = useState(0);
  const own = work.id !== DEFAULT_WORK;
  const save = (values: WorkPatch) => { editor.change(work.id, values); };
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
  } : {
    ...inSettings,
    view: view && { ...weighed(view, work), on: work.blocks ?? view.on },
    choose: async (wanted: string[]) => {
      const on = together(work.blocks ?? view?.on ?? [], wanted);
      const back = view && [...on].sort().join() === [...view.on].sort().join();
      editor.change(work.id, { blocks: back ? null : on }, { projectId: settings.projectId, scope: inSettings.scope });
    },
  };
  const store = async () => {
    const id = await editor.store();
    if (id === null) return;
    works.drafts.move(work.id, id);
    if (id === DEFAULT_WORK) await inSettings.reload();
  };
  const ready = editor.isNew || editor.dirty;
  const choices = {
    projectId: settings.projectId,
    knowledge: { chosen: work.knowledge, choose: (knowledge: string[]) => save({ knowledge }) },
    servers: { chosen: work.servers, choose: (servers: string[]) => save({ servers }) },
    skills: { chosen: work.skills, choose: (skills: string[]) => save({ skills }) },
  };
  const bare = !work.blocks?.some((id) => id !== "instructions") && !work.works.length;
  const untouched = !work.builtin && bare && !works.drafts.of(work.id);
  // Fields begin anew where a model or giving up changed them, also the one that the cursor is in.
  const version = `${work.id}-${works.drafts.count(work.id)}-${dropped}`;
  const instructions = ({ onClose, choice }: { onClose: () => void; choice: ReactNode }) => <InstructionsDrawer
    work={work} save={save} choice={choice} onClose={onClose}
    onStore={editor.dirty && !editor.isNew && !editor.saving ? () => { onClose(); void store(); } : undefined} />;
  const head = own && <>
    {untouched && <WishBox key={version} work={work} save={save} drafting={works.drafts.busy(work.id)}
      onDraft={(wish) => { void works.drafts.make(work, wish, settings.projectId); }} />}
    <DraftNotes work={work} drafts={works.drafts} openSection={openSection}
      onRefine={(wish) => works.drafts.refine(work, wish, settings.projectId)}
      onSchedule={settings.projectId && !editor.isNew
        ? () => setTiming({ id: work.id, times: timing.times + 1 }) : undefined} />
    <ModelBrick work={work} settings={settings} onModel={(model) => save({ model })} />
  </>;
  return <main className="conversation workbench" onKeyDown={(event) => {
    if (event.key.toLowerCase() !== "s" || !(event.metaKey || event.ctrlKey) || event.shiftKey || event.altKey) return;
    event.preventDefault();
    if (ready && !editor.saving) void store();
  }}>
    <header className="conversation-head topbar">
      {railToggle}
      <button type="button" className="text-button cap-back-button" onClick={onManage}>
        <ArrowLeft size={14} aria-hidden="true" /><span>{tr("web.works")}</span></button>
      <span className="cap-topbar-sep" aria-hidden="true">/</span>
      <div className="task-heading crumbs"><h1>{work.name}</h1></div>
      <span className="spacer" />
      {!editor.isNew && <WorkMenu work={work} works={works} onStart={onStart} onEdit={onEdit} onError={onError}
        onGone={() => { editor.discard(); onManage(); }}
        extra={own ? [] : defaultEntries(tr, inSettings, Boolean(settings.projectId), editor.discard)} />}
    </header>
    <div className="workbench-body">
      <div className="work-build">
        {own ? <WorkCard work={work} save={save} /> : <DefaultCard work={work} here={view?.source === "project"} />}
        <WorkBricksContext value={{ works: others, open: onEdit, choices: own ? choices : undefined }}>
          <BlocksSection blocks={blocks} openSection={openSection} head={head} instructions={instructions} />
        </WorkBricksContext>
        {own && <StartersEditor key={version} work={work} save={save} />}
        {own && !editor.isNew && <WorkSchedules key={`${work.id}-${timing.times}`} work={work}
          adding={timing.id === work.id ? firstTime(work, works.drafts.of(work.id)?.draft.cron) : undefined}
          projectId={settings.projectId} openSession={openSession} onError={onError} />}
        {ready && <footer className="work-save">
          <span className="hint" role="status">{editor.dirty && tr("web.work.unsaved")}</span>
          {!editor.isNew && <button type="button" className="button" disabled={editor.saving}
            onClick={() => { editor.discard(); setDropped(dropped + 1); }}>{tr("web.work.discard")}</button>}
          <button type="button" className="button primary" disabled={editor.saving}
            data-tip={SAVE_KEY} onClick={() => { void store(); }}>
            {tr(editor.isNew ? "web.work.create" : "web.work.save")}</button>
        </footer>}
      </div>
      <TryPane work={work} unsaved={editor.unsaved} onChange={save} drafts={drafts} settings={settings}
        model={work.model || defaultModel} />
    </div>
  </main>;
}

/** The default keeps its name; its instructions and blocks can be changed. */
function DefaultCard({ work, here }: { work: Work; here: boolean }) {
  const tr = useT();
  return <div className="work-card work-card-top">
    <WorkIcon work={work} size="large" />
    <div className="work-default"><h2>{work.name}{here && <Tag>{tr("web.blocks.project_only")}</Tag>}</h2>
      <p className="hint">{tr("web.work.default_note")}</p></div>
  </div>;
}

/** What only the default can do: be another one in this project, and have everything on again. */
function defaultEntries(
  tr: ReturnType<typeof useT>, blocks: BlocksState, hasProject: boolean, discard: () => void,
): MenuEntry[] {
  const { view } = blocks;
  if (!view || view.locked) return [];
  const here = view.source === "project";
  return [
    ...(view.preset === "all" ? [] : [{ label: tr("web.blocks.reset"), icon: <Icon name="retry" size={14} />,
      onSelect: () => { discard(); void blocks.reset(); } }]),
    ...(hasProject ? ["separator" as const, { label: tr("web.blocks.project_only"), on: here,
      onSelect: () => { discard(); void (here ? blocks.leaveProject() : blocks.choose(view.on, "project")); } }] : []),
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
