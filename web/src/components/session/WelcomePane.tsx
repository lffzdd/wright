import { BookOpen, Bug, Compass, Lightning } from "@phosphor-icons/react";
import type { ComponentProps, ReactNode } from "react";
import { useT } from "../../i18n";
import { Composer, ComposerHints, EnvironmentChoice } from "../composer/Composer";
import { ProjectHooksApproval } from "../composer/HooksApproval";
import { ProjectMcpApproval } from "../composer/McpApproval";
import type { Draft } from "../composer/draft";
import { LogoMark } from "../ui/chromeIcons";

const STARTERS = [
  ["explain", Compass],
  ["fix_test", Bug],
  ["review", BookOpen],
  ["tests", Lightning],
] as const;

type ComposerProps = ComponentProps<typeof Composer>;

/** The new-session screen: starters, where the work runs, and the first prompt. Nothing is created until it is sent. */
export function WelcomePane({
  draftKey, draft, updateDraft, projectName, railToggle, branchChip, git, workLabel, composer,
}: {
  draftKey: string;
  draft: Draft;
  updateDraft: ComposerProps["updateDraft"];
  projectName: string;
  railToggle: ReactNode;
  branchChip: ReactNode;
  git: boolean;
  workLabel: string;
  composer: Pick<ComposerProps,
    "sendWithModifier" | "projectId" | "models" | "currentModel" | "modelOverview" | "onModel" | "onManageModels"
    | "interactionMode" | "permissionMode" | "onPolicy" | "submit">;
}) {
  const tr = useT();
  const applyStarter = (key: (typeof STARTERS)[number][0]) =>
    updateDraft(draftKey, (current) => ({ ...current, prompt: tr(`web.starter.${key}.prompt`) }));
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
            <div className="welcome-starters sugs">
              {STARTERS.map(([key, StarterIcon]) => <button type="button" key={key} className="welcome-starter sug"
                onClick={() => applyStarter(key)}>
                <b><StarterIcon className="ic" size={15} aria-hidden="true" />{tr(`web.starter.${key}.title`)}</b>
                <span>{tr(`web.starter.${key}.help`)}</span>
              </button>)}
            </div>
            <EnvironmentChoice sessionId={draftKey} draft={draft} updateDraft={updateDraft}
              git={git} workLabel={workLabel} />
          </div>
          <div className="composer-wrap">
            <div className="composer-inner">
              <ProjectMcpApproval projectId={composer.projectId ?? null} />
              <ProjectHooksApproval projectId={composer.projectId ?? null} />
              <Composer
                key={draftKey}
                {...composer}
                sessionId={draftKey}
                deferUploads
                connection="connected"
                draft={draft}
                updateDraft={updateDraft}
                running={false}
                executionMode={draft.execution_mode ?? "sandbox"}
                cancel={async () => undefined}
              />
              <ComposerHints />
            </div>
          </div>
        </div>
      </div>
    </div>
  </>;
}
