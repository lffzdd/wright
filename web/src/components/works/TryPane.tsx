import { ArrowCounterClockwise } from "@phosphor-icons/react";
import type { useDrafts } from "../../app/useDrafts";
import type { Works } from "../../app/useWorks";
import { useT } from "../../i18n";
import type { Work } from "../../types";
import { Composer } from "../composer/Composer";
import type { SideSettings } from "../side/sideContext";
import { SmallConversation } from "../side/SidePanel";
import { WorkIcon } from "./WorkIcon";
import { useTryChat } from "./useTryChat";

/** Talk to the work while it is being put together. */
export function TryPane({ work, works, drafts, settings, model }: {
  work: Work; works: Works; drafts: ReturnType<typeof useDrafts>; settings: SideSettings;
  /** The one it would answer with. */
  model: string;
}) {
  const tr = useT();
  const { chat, owner, started, restart } = useTryChat(work, settings.projectId, works, drafts);
  const ask = (text: string) => { chat.submit(crypto.randomUUID(), text, []).catch(chat.fail); };
  return <section className="work-try" aria-label={tr("web.work.try")}>
    <header><h2>{tr("web.work.try")}</h2>
      {started && <button type="button" className="text-button" onClick={restart}>
        <ArrowCounterClockwise size={13} />{tr("web.work.try_again")}</button>}
    </header>
    {chat.state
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
      </div>}
  </section>;
}
