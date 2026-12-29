import { ArrowCounterClockwise } from "@phosphor-icons/react";
import { useState } from "react";
import type { useDrafts } from "../../app/useDrafts";
import { useT } from "../../i18n";
import type { Work } from "../../types";
import { Composer } from "../composer/Composer";
import type { SideSettings } from "../side/sideContext";
import { SegmentedControl } from "../ui/SegmentedControl";
import { SmallConversation } from "../side/SidePanel";
import { ChecksView } from "./ChecksView";
import { useWorkChecks } from "./useWorkChecks";
import { WorkIcon } from "./WorkIcon";
import { useTryChat } from "./useTryChat";

/** Talk to the work while it is being put together. */
export function TryPane({ work, drafts, settings, model }: {
  work: Work; drafts: ReturnType<typeof useDrafts>; settings: SideSettings;
  /** The one it would answer with. */
  model: string;
}) {
  const tr = useT();
  const [shown, setShown] = useState<"talk" | "checks">("talk");
  const checks = useWorkChecks(work, settings.projectId);
  const { chat, owner, started, restart } = useTryChat(work, settings.projectId, drafts, checks.keep);
  const count = checks.view?.checks.length ?? 0;
  const asking = shown === "checks" && count > 0;
  const ask = (text: string) => { chat.submit(crypto.randomUUID(), text, []).catch(chat.fail); };
  return <section className="work-try" aria-label={tr("web.work.try")}>
    <header>{count > 0 ? <SegmentedControl value={asking ? "checks" : "talk"} ariaLabel={tr("web.work.try")} onChange={setShown}
      options={[
        { value: "talk", label: tr("web.work.try") }, { value: "checks", label: tr("web.check.tab", { count }) },
      ]} /> : <h2>{tr("web.work.try")}</h2>}
      {!asking && started && <button type="button" className="text-button" onClick={restart}>
        <ArrowCounterClockwise size={13} />{tr("web.work.try_again")}</button>}
    </header>
    {asking && checks.view && <ChecksView checks={checks} view={checks.view} work={work} />}
    {!asking && (chat.state
      ? <SmallConversation chat={chat} state={chat.state} settings={settings} placeholder={tr("web.work.try_placeholder")} />
      : <div className="aside-chat conversation">
        <div className="work-try-empty">
          <WorkIcon work={work} size="large" />
          <p className="hint">{tr("web.work.try_hint")}</p>
          {work.starters.map(({ title, prompt }) => <button key={title} type="button" className="button" title={prompt}
            onClick={() => ask(prompt)}>{title}</button>)}
        </div>
        {chat.error && <p className="form-error" role="alert">{chat.error}</p>}
        <div className="composer-wrap"><div className="composer-inner">
          <Composer sessionId={owner} projectId={settings.projectId} sendWithModifier={settings.sendWithModifier}
            deferUploads connection="connected" draft={chat.draft} updateDraft={chat.updateDraft} submit={chat.submit}
            cancel={async () => undefined} running={started} models={settings.models} currentModel={model}
            modelOverview={settings.modelOverview} placeholder={tr("web.work.try_placeholder")} />
        </div></div>
      </div>)}
    {!asking && checks.error && <p className="form-error" role="alert">{checks.error}</p>}
  </section>;
}
