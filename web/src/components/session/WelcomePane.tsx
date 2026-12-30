import { useEffect, useRef, useState, type ComponentProps, type ReactNode } from "react";
import { LOCAL_DRAFT } from "../../app/useDrafts";
import { focusComposer } from "../../app/useWorkspaceLayout";
import { useT } from "../../i18n";
import { Composer, ComposerHints } from "../composer/Composer";
import { EnvironmentChoice } from "../composer/EnvironmentChoice";
import { ProjectHooksApproval } from "../composer/HooksApproval";
import { ProjectMcpApproval } from "../composer/McpApproval";
import { useWorktreeSetup } from "../composer/useWorktreeSetup";
import { WorktreeSetupApproval } from "../composer/WorktreeStart";
import type { Draft } from "../composer/draft";
import { draftEffort } from "../composer/effort";
import type { ReasoningEffort, RuntimeSettingsView, Work } from "../../types";
import { PickUp, usePickUp } from "./PickUp";
import { WorkFront, WorkStarters } from "../works/WorkFront";
import { useWorkRecent, WorkRecent, type RecentSource } from "../works/WorkRecent";

type ComposerProps = ComponentProps<typeof Composer>;

/** Stands in for the starters while there is no model that could answer them. */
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

/** The new-session screen: starters, where the work runs, and the first prompt. Nothing is created until it is sent. */
export function WelcomePane({
  draftKey, draft, updateDraft, projectName, railToggle, branchChip, git, workLabel, composer, view, effort, work,
  onEditWork, picker, recent, onError,
}: {
  /** Who will answer. */
  work: Work;
  onEditWork?: () => void;
  /** Stands in for the work until one was chosen for the first time. */
  picker?: ReactNode;
  recent: RecentSource;
  onError: (error: unknown) => void;
  draftKey: string;
  draft: Draft;
  updateDraft: ComposerProps["updateDraft"];
  projectName: string;
  railToggle: ReactNode;
  branchChip: ReactNode;
  git: boolean;
  workLabel: string;
  view?: RuntimeSettingsView | null;
  /** The reasoning effort chosen here, if any. */
  effort?: ReasoningEffort;
  composer: Pick<ComposerProps,
    "sendWithModifier" | "projectId" | "models" | "currentModel" | "modelOverview" | "onModel" | "onEffort" | "onManageModels"
    | "interactionMode" | "permissionMode" | "onPolicy" | "submit" | "blocks">;
}) {
  const tr = useT();
  const composerKey = useComposerKey(draftKey);
  const chosen = composer.currentModel;
  const lately = useWorkRecent(work, composer.projectId ?? null, recent);
  const remembers = view?.settings?.find((item) => item.key === "memory.enabled")?.value !== false;
  const underWay = usePickUp(composer.projectId ?? null, Boolean(picker) || !remembers);
  const used = !picker && lately.rows.length > 0;
  const busy = used || underWay.matters.length > 0;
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
            {picker || <WorkFront work={work} projectName={projectName} onEdit={onEditWork} />}
            {underWay.matters.length > 0 && <PickUp {...underWay} onPick={applyStarter} onError={onError} />}
            {used && <WorkRecent {...lately} work={work} source={recent} onError={onError} />}
            {composer.modelOverview && !chosen && !composer.models?.length
              ? <ConnectModel onConnect={composer.onManageModels} />
              : !picker && <WorkStarters work={work} compact={busy} onPick={applyStarter} />}
            <EnvironmentChoice sessionId={draftKey} draft={draft} updateDraft={updateDraft}
              git={git} workLabel={workLabel} setup={setup} />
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
              <ComposerHints sendWithModifier={composer.sendWithModifier} />
            </div>
          </div>
        </div>
      </div>
    </div>
  </>;
}
