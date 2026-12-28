import { BookOpen, Bug, Compass, Lightning } from "@phosphor-icons/react";
import { useEffect, useRef, type ComponentProps, type ReactNode } from "react";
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
import type { ReasoningEffort, RuntimeSettingsView } from "../../types";
import { LogoMark } from "../ui/chromeIcons";

const STARTERS = [
  ["explain", Compass],
  ["fix_test", Bug],
  ["review", BookOpen],
  ["tests", Lightning],
] as const;

type ComposerProps = ComponentProps<typeof Composer>;

/** Stands in for the starters while there is no model that could answer them. */
function ConnectModel({ onConnect }: { onConnect?: () => void }) {
  const tr = useT();
  return <section className="welcome-connect" aria-label={tr("web.connect_model_title")}>
    <div><b>{tr("web.connect_model_title")}</b><p>{tr("web.connect_model_help")}</p></div>
    <button type="button" className="button primary" onClick={onConnect}>{tr("web.connect_model")}</button>
  </section>;
}

/** The new-session screen: starters, where the work runs, and the first prompt. Nothing is created until it is sent. */
export function WelcomePane({
  draftKey, draft, updateDraft, projectName, railToggle, branchChip, git, workLabel, composer, view, effort,
}: {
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
  const chosen = composer.currentModel;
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
  const applyStarter = (key: (typeof STARTERS)[number][0]) => {
    updateDraft(draftKey, (current) => ({ ...current, prompt: tr(`web.starter.${key}.prompt`) }));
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
            <span className="welcome-mark logo" aria-hidden="true"><LogoMark size={24} /></span>
            <h1 className="welcome-title">{tr("web.welcome_today")}</h1>
            <p className="hint">{tr("web.welcome_help", { name: projectName })}</p>
            {composer.modelOverview && !chosen && !composer.models?.length
              ? <ConnectModel onConnect={composer.onManageModels} />
              : <div className="welcome-starters sugs">
                {STARTERS.map(([key, StarterIcon]) => <button type="button" key={key} className="welcome-starter sug"
                  onClick={() => applyStarter(key)}>
                  <b><StarterIcon className="ic" size={15} aria-hidden="true" />{tr(`web.starter.${key}.title`)}</b>
                  <span>{tr(`web.starter.${key}.help`)}</span>
                </button>)}
              </div>}
            <EnvironmentChoice sessionId={draftKey} draft={draft} updateDraft={updateDraft}
              git={git} workLabel={workLabel} setup={setup} />
          </div>
          <div className="composer-wrap">
            <div className="composer-inner">
              <ProjectMcpApproval projectId={composer.projectId ?? null} />
              <ProjectHooksApproval projectId={composer.projectId ?? null} />
              {isolated && <WorktreeSetupApproval setup={setup} />}
              <Composer
                key={draftKey}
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
