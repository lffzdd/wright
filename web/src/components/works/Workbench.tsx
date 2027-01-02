import { ArrowLeft } from "@phosphor-icons/react";
import { useState, type ReactNode } from "react";
import type { useDrafts } from "../../app/useDrafts";
import { firstSchedule } from "../../app/useWorkDrafts";
import { DEFAULT_WORK } from "../../app/useWorkEditor";
import type { Works } from "../../app/useWorks";
import { useT } from "../../i18n";
import type { BlockPlace, BlocksView, Work, WorkPatch } from "../../types";
import { buildComposerModelMenu, modelTriggerLeading } from "../composer/buildModelMenu";
import { BlocksSection } from "../panels/settings/blocks/BlocksSection";
import { useBlocks, type BlocksState } from "../panels/settings/blocks/useBlocks";
import { useReloadOnChange } from "../panels/settings/resources";
import type { Place } from "../panels/settings/entries";
import type { Run } from "../panels/settings/useRuntimeSettings";
import type { SideSettings } from "../side/sideContext";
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

/** Where a work is put together: what it is made of on the left, a conversation with it on the right. */
export function Workbench({
  works, drafts, settings, defaultModel, railToggle, settingsShown, onManage,
  openSection, onStart, onEdit, openSession, onError,
}: WorkbenchHost) {
  const tr = useT();
  const { editor } = works;
  const { work } = editor;
  /** The work that was created right here, and what its form for a time begins with, if one is still to be said. */
  const [made, setMade] = useState<{ id: string; start?: ReturnType<typeof firstSchedule> }>({ id: "" });
  /** How often the changes were given up: fields begin anew then. */
  const [dropped, setDropped] = useState(0);
  const own = work.id !== DEFAULT_WORK;
  const save = (values: WorkPatch) => { editor.change(work.id, values); };
  const run: Run = async (task) => {
    try { return await task(); } catch (error) { onError(error); return undefined; }
  };
  const inSettings = useBlocks(settings.projectId, run, () => undefined, work.model || defaultModel);
  const { view } = inSettings;
  useReloadOnChange(settingsShown, inSettings.reload);
  const others = works.works.filter(({ id }) => id !== work.id && id !== DEFAULT_WORK);
  // What is being changed here does not say how the saved one is arranged, which is kept at once.
  const placed = editor.isNew ? work : works.find(work.id);
  const board = view && { ...boardOf(view, work, others), ...arrangement(view, placed, editor.isNew) };
  // A work has its own set, whatever the settings say; what its bricks weigh is the same.
  const blocks = own ? {
    ...inSettings,
    view: board,
    choose: async (on: string[]) => save(fromBoard(board?.on ?? [], on)),
    arrange: async (layout: BlockPlace[][] | null) => {
      if (editor.isNew) save({ layout });
      else await works.arrange(work.id, layout);
    },
  } : {
    ...inSettings,
    // A copy of it begins with its arrangement.
    arrange: (layout: BlockPlace[][] | null) => inSettings.arrange(layout).then(works.reload),
    view: view && { ...weighed(view, work), on: work.blocks ?? view.on },
    choose: async (on: string[]) => {
      const back = view && [...on].sort().join() === [...view.on].sort().join();
      editor.change(work.id, { blocks: back ? null : on }, { projectId: settings.projectId, scope: inSettings.scope });
    },
  };
  const model = work.model || defaultModel;
  const drafted = editor.isNew ? works.drafts.of(work.id) : undefined;
  const store = async () => {
    const start = drafted?.timed ? firstSchedule(work, drafted) : undefined;
    const id = await editor.store();
    if (id === null) return;
    if (editor.isNew) setMade({ id, start: start?.trigger ? undefined : start });
    if (id === DEFAULT_WORK) await inSettings.reload();
  };
  const ready = editor.isNew || editor.dirty;
  const choices = {
    projectId: settings.projectId,
    knowledge: { chosen: work.knowledge, choose: (knowledge: string[]) => save({ knowledge }) },
    servers: { chosen: work.servers, choose: (servers: string[]) => save({ servers }) },
    skills: { chosen: work.skills, choose: (skills: string[]) => save({ skills }) },
  };
  const reasons = drafted && Object.fromEntries(drafted.draft.reasons.map(({ id, why }) => [id, why]));
  // Fields begin anew where a model or giving up changed them, also the one that the cursor is in.
  const version = `${work.id}-${works.drafts.count(work.id)}-${dropped}`;
  const instructions = ({ onClose, choice }: { onClose: () => void; choice: ReactNode }) => <InstructionsDrawer
    work={work} save={save} choice={choice} onClose={onClose}
    onStore={editor.dirty && !editor.isNew && !editor.saving ? () => { onClose(); void store(); } : undefined} />;
  const head = own && <ModelBrick work={work} settings={settings} onModel={(chosen) => save({ model: chosen })} />;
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
        {editor.isNew && !drafted && <WishBox key={`wish-${version}`} work={work} save={save}
          drafting={works.drafts.busy(work.id)}
          onDraft={(wish) => { void works.drafts.make(work, wish, settings.projectId, model); }} />}
        {drafted && <DraftNotes work={work} drafts={works.drafts} save={save} openSection={openSection}
          timeless={!settings.projectId}
          onRefine={(wish) => works.drafts.refine(work, wish, settings.projectId, model)} />}
        <WorkBricksContext value={{ works: others, open: onEdit, reasons, choices: own ? choices : undefined }}>
          <BlocksSection blocks={blocks} openSection={openSection} head={head} instructions={instructions} />
        </WorkBricksContext>
        {own && <StartersEditor key={`starters-${version}`} work={work} save={save} />}
        {own && !editor.isNew && <WorkSchedules key={`${work.id}-${String(Boolean(made.start))}`} work={work} adding={made.start}
          projectId={settings.projectId} openSession={openSession} onError={onError} />}
        {ready && <footer className="work-save">
          <span className="hint" role="status">{editor.dirty && tr("web.work.unsaved")}</span>
          {!editor.isNew && <button type="button" className="button" disabled={editor.saving}
            onClick={() => { editor.discard(); setDropped(dropped + 1); }}>{tr("web.work.discard")}</button>}
          <button type="button" className="button primary" disabled={editor.saving}
            data-tip={SAVE_KEY} onClick={() => { void store(); }}>
            {tr(editor.isNew ? "web.work.create" : "web.work.save")}</button>
        </footer>}
        {!ready && made.id === work.id && <footer className="work-save">
          <span className="hint" role="status">{tr("web.work.created")}</span>
          <button type="button" className="button primary" onClick={() => onStart(work.id)}>{tr("web.work.use")}</button>
        </footer>}
      </div>
      <TryPane work={work} unsaved={editor.unsaved} onChange={save} drafts={drafts} settings={settings}
        model={model} />
    </div>
  </main>;
}

/** Where the blocks of a preset stand. A new one begins like the default. */
const arrangement = (view: BlocksView, work: Work | undefined, isNew: boolean): Partial<BlocksView> => ({
  layout: work?.layout ?? view.layout, own_layout: isNew ? Boolean(work?.layout) : work?.own_layout,
});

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
  return <Select className="select block-card on model-brick" ariaLabel={tr("web.block.model")} value={work.model || follow}
    leading={modelTriggerLeading(settings.modelOverview, work.model) ?? <Icon name="sparkle" size={14} />} wide menuItems={items}
    onChange={onModel} title={tr("web.block.model")} />;
}
