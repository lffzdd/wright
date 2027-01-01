import { Sparkle } from "@phosphor-icons/react";
import { useContext } from "react";
import { WorksContext } from "../../app/useWorks";
import { useT } from "../../i18n";
import { asRecord, textOf } from "./values";

/** What a new preset is to do, empty if nobody said; null when it is another call or has no answer yet. */
export function proposedPreset(name: string | undefined, data: unknown): string | null {
  const result = name === "suggest_preset" ? asRecord(data) : null;
  return result && "wish" in result ? textOf(result.wish) : null;
}

/** A preset that was asked for in a conversation. It is put together and created on the page for it, as every other. */
export function PresetOffer({ wish, callId, enter }: { wish: string; callId?: string; enter?: boolean }) {
  const tr = useT();
  const begin = useContext(WorksContext)?.begin;
  return <div className={`tl-indent${enter ? " enter" : ""}`} data-call-id={callId}>
    <section className="block-offer" aria-label={tr("web.work.new")}>
      <header className="rule-head"><b>{tr("web.work.new")}</b></header>
      <p className="preset-wish">{wish || tr("web.work.say_there")}</p>
      <div className="block-offer-foot">
        {begin ? <button type="button" className="button primary" onClick={() => { void begin(wish); }}>
          <Sparkle size={14} />{tr(wish ? "web.work.draft" : "web.work.begin")}</button>
          : <span className="hint">{tr("web.work.on_computer")}</span>}
      </div>
    </section>
  </div>;
}
