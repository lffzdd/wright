import { useState } from "react";
import { useT } from "../../../i18n";
import type { KnowledgeStatusView } from "../../../types";
import { HelpTip } from "../../ui/Drawer";
import { Select } from "../../ui/Select";
import { Switch, Tag } from "../capability";
import type { SectionContext } from "./entries";

type Kind = "embedding" | "rerank";

/** Keywords, vectors beside them, and a rerank model after both. */
export function KnowledgeMethods({ ctx, status }: { ctx: SectionContext; status: KnowledgeStatusView | null }) {
  const tr = useT();
  return <section className="knowledge-methods">
    <div className="knowledge-head"><h3>{tr("web.knowledge.methods")}</h3><HelpTip text={tr("web.knowledge.methods_hint")} /></div>
    <div className="knowledge-steps">
      <div className="knowledge-step">
        <div className="knowledge-step-head"><b>{tr("web.knowledge.keyword")}</b><HelpTip text={tr("web.knowledge.keyword_hint")} />
          <span className="spacer" /><Tag>{tr("web.knowledge.always_on")}</Tag></div>
        <span className="knowledge-goes">{tr("web.knowledge.stays_here")}</span>
      </div>
      <ModelStep kind="embedding" ctx={ctx} problem={status?.embedding.problem ?? ""} />
      <ModelStep kind="rerank" ctx={ctx} problem={status?.rerank.problem ?? ""} />
    </div>
  </section>;
}

function ModelStep({ kind, ctx, problem }: { kind: Kind; ctx: SectionContext; problem: string }) {
  const tr = useT();
  const key = `knowledge.${kind}_model`;
  const item = ctx.runtime.item(key);
  const value = String(item?.value ?? "");
  // Turning it on again brings back the model that was used.
  const [last, setLast] = useState("");
  const listed = ctx.runtime.view?.models?.[`${kind}_models`] ?? [];
  const models = value && !listed.includes(value) ? [value, ...listed] : listed;
  const providerOf = (ref: string) => {
    const id = ref.split("/")[0];
    return ctx.runtime.view?.models?.providers.find((provider) => provider.id === id)?.name ?? id;
  };
  const choose = (next: string) => {
    if (value) setLast(value);
    void ctx.field.save(key, next || null, "user");
  };
  const locked = Boolean(item?.env_override);
  const first = last && models.includes(last) ? last : models[0];
  const goes = value ? tr(`web.knowledge.${kind}_goes`, { provider: providerOf(value) }) : tr(`web.knowledge.${kind}_would_go`);
  return <div className="knowledge-step">
    <div className="knowledge-step-head"><b>{tr(`web.knowledge.${kind}`)}</b>
      <HelpTip text={tr(`web.knowledge.${kind}_hint`)} /><span className="spacer" />
      {models.length > 0 && <Switch compact label={tr(`web.knowledge.${kind}`)} checked={Boolean(value)} disabled={locked}
        onChange={(on) => choose(on ? first : "")} />}</div>
    {value && <Select className="field-select" matchWidth ariaLabel={tr(`web.setting.${key}`)} value={value} disabled={locked} onChange={choose}
      options={models.map((ref) => ({ value: ref, label: `${ref.split("/").at(-1)} · ${providerOf(ref)}` }))} />}
    {models.length > 0 ? <span className="knowledge-goes">{goes}</span>
      : <button type="button" className="text-button" data-tip={tr("web.knowledge.no_models")} onClick={() => ctx.openSection("models")}>
        {tr(`web.knowledge.${kind}_add`)}</button>}
    {problem && <span className="settings-problem" role="note">{problem}</span>}
  </div>;
}
