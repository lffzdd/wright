import { useState, type ReactNode } from "react";
import { api } from "../../api";
import { downloadText } from "../../app/browser";
import type { useDrafts } from "../../app/useDrafts";
import { DEFAULT_WORK, type Works } from "../../app/useWorks";
import { useT } from "../../i18n";
import type { Work, WorkPatch } from "../../types";
import { buildComposerModelMenu, modelTriggerLeading } from "../composer/buildModelMenu";
import { BlocksSection } from "../panels/settings/blocks/BlocksSection";
import type { ScheduleStart } from "../panels/ScheduleForm";
import { useBlocks } from "../panels/settings/blocks/useBlocks";
import type { SectionId } from "../panels/settings/entries";
import type { Run } from "../panels/settings/useRuntimeSettings";
import type { SideSettings } from "../side/sideContext";
import { readClock } from "../panels/trigger";
import { confirmDialog } from "../ui/dialogs";
import { Icon } from "../ui/Icon";
import { MenuButton, type MenuEntry } from "../ui/Menu";
import { Select } from "../ui/Select";
import { DraftNotes } from "./DraftNotes";
import { TryPane } from "./TryPane";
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
  works, drafts, settings, defaultModel, railToggle, openSection, onStart, openSession, onError,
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
  const others = works.works.filter(({ id }) => id !== work.id && id !== DEFAULT_WORK);
  const board = view && boardOf(view, work, others);
  // A work has its own set, whatever the settings say; what its bricks weigh is the same.
  const blocks = own ? {
    ...inSettings,
    view: board,
    choose: async (on: string[]) => save(fromBoard(board?.on ?? [], on)),
  } : inSettings;
  const sources = {
    chosen: work.knowledge, choose: (knowledge: string[]) => save({ knowledge }), projectId: settings.projectId,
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
      <div className="task-heading crumbs"><h1>{tr("web.work.bench")}</h1></div>
      {own && <span className="hint" role="status" data-tip={tr("web.work.autosave")}>
        {tr(works.saving ? "web.work.saving" : "web.work.saved")}</span>}
      <span className="spacer" />
      <WorkMenu work={work} works={works} onError={onError} onGone={() => works.edit(DEFAULT_WORK)} />
      <button type="button" className="button primary" onClick={() => onStart(work.id)}>{tr("web.work.use")}</button>
    </header>
    <div className="workbench-body">
      <div className="work-build">
        {own ? <WorkCard work={work} save={save} /> : <p className="hint">{tr("web.work.default_note")}</p>}
        {own && <DraftNotes work={work} drafts={works.drafts} openSection={openSection}
          onSchedule={settings.projectId ? () => setTiming({ id: work.id, times: timing.times + 1 }) : undefined} />}
        <WorkBricksContext value={{ works: others, open: works.edit, sources: own ? sources : undefined }}>
          <BlocksSection blocks={blocks} openSection={openSection} head={head} looseOnly />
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

function WorkMenu({ work, works, onGone, onError }: {
  work: Work; works: Works; onGone: () => void; onError: (error: unknown) => void;
}) {
  const tr = useT();
  const copy = async () => {
    const { description, icon, color, instructions, model, effort, blocks, works: fitted, knowledge, starters } = work;
    const name = tr("web.work.copy_name", { name: work.name });
    const values = {
      name, description, icon, color, instructions, model, effort, blocks, works: fitted, knowledge, starters,
    };
    const made = await works.create(values);
    if (made) works.edit(made.id);
  };
  const share = async () => {
    try {
      const file = await api.shareWork(work.id);
      downloadText(file.file_name, file.text);
    } catch (error) { onError(error); }
  };
  const reset = async () => {
    const title = `${tr("web.work.reset")}?`;
    const message = tr("web.work.reset_help", { name: work.name });
    if (await confirmDialog({ title, message, confirmLabel: tr("web.work.reset"), danger: true })) await works.remove(work.id);
  };
  const remove = async () => {
    const title = tr("web.work.delete_title", { name: work.name });
    const message = tr("web.work.delete_help");
    if (!await confirmDialog({ title, message, confirmLabel: tr("web.work.delete"), danger: true })) return;
    onGone();
    await works.remove(work.id);
  };
  const items: MenuEntry[] = [
    { label: tr("web.work.copy"), icon: <Icon name="copy" size={14} />, onSelect: () => { void copy(); } },
    ...(work.id === DEFAULT_WORK ? [] : [{ label: tr("web.work.export"), icon: <Icon name="download" size={14} />,
      onSelect: () => { void share(); } }]),
    ...(work.changed && work.builtin ? [{ label: tr("web.work.reset"), icon: <Icon name="retry" size={14} />,
      onSelect: () => { void reset(); } }] : []),
    ...(work.builtin ? [] : [{ label: tr("web.work.delete"), icon: <Icon name="trash" size={14} />, danger: true,
      onSelect: () => { void remove(); } }]),
  ];
  return <MenuButton label={tr("web.work.more")} items={items}><Icon name="dots" size={16} /></MenuButton>;
}
