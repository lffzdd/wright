import { useEffect, useRef, useState, type ComponentProps, type ReactNode } from "react";
import { LOCAL_DRAFT } from "../../app/useDrafts";
import { focusComposer } from "../../app/useWorkspaceLayout";
import { useT } from "../../i18n";
import { DEFAULT_WORK } from "../../app/useWorkEditor";
import { Composer } from "../composer/Composer";
import { EnvironmentChoice } from "../composer/EnvironmentChoice";
import type { Folders } from "../composer/FolderChoice";
import { ProjectHooksApproval } from "../composer/HooksApproval";
import { ProjectMcpApproval } from "../composer/McpApproval";
import { useWorktreeSetup } from "../composer/useWorktreeSetup";
import { WorktreeSetupApproval } from "../composer/WorktreeStart";
import type { Draft } from "../composer/draft";
import { draftEffort } from "../composer/effort";
import type { ReasoningEffort, RuntimeSettingsView, Work } from "../../types";
import { PickUp, usePickUp } from "./PickUp";
import { NewSessionBoard, WorkChoice, type WorkChoices } from "../works/WorkChoice";
import { WorkFront, WorkStarters } from "../works/WorkFront";
import { useWorkRecent, WorkRecent, type RecentSource } from "../works/WorkRecent";

type ComposerProps = ComponentProps<typeof Composer>;

/** Shown while there is no model that could answer. */
function ConnectModel({ onConnect }: { onConnect?: () => void }) {
  const tr = useT();
  return <section className="welcome-connect" aria-label={tr("web.connect_model_title")}>
    <div><b>{tr("web.connect_model_title")}</b><p>{tr("web.connect_model_help")}</p></div>
    <button type="button" className="button primary" onClick={onConnect}>{tr("web.connect_model")}</button>
  </section>;
}

/** A box for each project. The one shown before the project was known goes on, so that no key pressed then is lost. */
function useComposerKey(owner: string): string {
  const [box, setBox] = useState({ owner, key: owner });
  if (box.owner === owner) return box.key;
  const next = { owner, key: box.owner === LOCAL_DRAFT ? box.key : owner };
  setBox(next);
  return next.key;
}

/** The new-session screen: the first prompt, its folder, and what is under way. Nothing is created until it is sent. */
export function WelcomePane({
  draftKey, draft, updateDraft, railToggle, branchChip, git, folders, composer, view, effort, work,
  choices, recent, onError,
}: {
  /** Who will answer. */
  work: Work;
  choices?: WorkChoices;
  recent: RecentSource;
  onError: (error: unknown) => void;
  draftKey: string;
  draft: Draft;
  updateDraft: ComposerProps["updateDraft"];
  railToggle: ReactNode;
  branchChip: ReactNode;
  git: boolean;
  folders?: Folders;
  view?: RuntimeSettingsView | null;
  /** The reasoning effort chosen here, if any. */
  effort?: ReasoningEffort;
  composer: Pick<ComposerProps,
    "sendWithModifier" | "projectId" | "models" | "currentModel" | "modelOverview" | "onModel" | "onEffort" | "onManageModels"
    | "interactionMode" | "permissionMode" | "onPolicy" | "submit">;
}) {
  const tr = useT();
  const composerKey = useComposerKey(draftKey);
  const chosen = composer.currentModel;
  const lately = useWorkRecent(work, composer.projectId ?? null, recent);
  const remembers = view?.settings?.find((item) => item.key === "memory.enabled")?.value !== false;
  const underWay = usePickUp(composer.projectId ?? null, !remembers);
  const [board, setBoard] = useState(false);
  const own = work.id !== DEFAULT_WORK;
  const isolated = draft.environment === "worktree";
  const setup = useWorktreeSetup(composer.projectId ?? null, isolated);
  // The complaint about a missing model is over once there is one.
  const before = useRef(chosen);
  useEffect(() => {
    if (chosen && !before.current) {
      updateDraft(draftKey, (current) => current.phase === "rejected" ? { ...current, phase: "idle", reason: "" } : current);
    }
    before.current = chosen;
  }, [chosen, draftKey, updateDraft]);
  const applyStarter = (prompt: string) => {
    updateDraft(draftKey, (current) => ({ ...current, prompt }));
    focusComposer();
  };
  return <>
    <div className="conversation-head topbar">
      {railToggle}<div className="task-heading crumbs"><h1>{tr("web.no_session")}</h1>{branchChip}</div>
    </div>
    <div className="conversation-body welcome-body">
      <div className="conversation-scroll">
        <div className="conversation-main">
          <div className="timeline welcome-pane empty">
            {own ? <WorkFront work={work} />
              : <h1 className="welcome-title">{tr("web.welcome_title")}</h1>}
            {composer.modelOverview && !chosen && !composer.models?.length
              && <ConnectModel onConnect={composer.onManageModels} />}
          </div>
          <div className="composer-wrap">
            <div className="composer-inner">
              <ProjectMcpApproval projectId={composer.projectId ?? null} />
              <ProjectHooksApproval projectId={composer.projectId ?? null} />
              {isolated && <WorktreeSetupApproval setup={setup} />}
              <Composer
                key={composerKey}
                {...composer}
                effort={draftEffort(view, chosen, effort)}
                sessionId={draftKey}
                deferUploads
                connection="connected"
                draft={draft}
                updateDraft={updateDraft}
                running={false}
                executionMode={draft.execution_mode ?? "sandbox"}
                cancel={async () => undefined}
              />
              <EnvironmentChoice sessionId={draftKey} draft={draft} updateDraft={updateDraft}
                git={git} folders={folders} setup={setup}
                preset={choices && <WorkChoice work={work} mix={choices.mix} open={board}
                  onToggle={() => setBoard(!board)} />} />
              {choices && board && <NewSessionBoard {...choices} work={work} settings={view}
                projectId={composer.projectId ?? null} model={chosen ?? ""} />}
            </div>
          </div>
          <div className="timeline welcome-pane welcome-after">
            {own && <WorkStarters work={work} onPick={applyStarter} />}
            {underWay.matters.length > 0 && <PickUp {...underWay} onPick={applyStarter} onError={onError} />}
            {own && lately.rows.length > 0 && <WorkRecent {...lately} work={work} source={recent} onError={onError} />}
          </div>
        </div>
      </div>
    </div>
  </>;
}
