import { useState } from "react";
import { useT } from "../../../i18n";
import type { KnowledgeStatusView } from "../../../types";
import { Icon } from "../../ui/Icon";
import { Select } from "../../ui/Select";
import { Switch, Tag } from "../capability";
import type { SectionContext } from "./entries";

type Kind = "embedding" | "rerank";

/** Keywords, vectors beside them, and a rerank model after both. */
export function KnowledgeMethods({ ctx, status }: { ctx: SectionContext; status: KnowledgeStatusView | null }) {
  const tr = useT();
  const listed = ctx.runtime.view?.models;
  const none = !listed?.embedding_models?.length && !listed?.rerank_models?.length;
  return <section className="knowledge-methods">
    <h3>{tr("web.knowledge.methods")}</h3>
    <p className="hint">{tr("web.knowledge.methods_hint")}</p>
    <div className="knowledge-steps">
      <div className="knowledge-step">
        <div className="knowledge-step-head"><b>{tr("web.knowledge.keyword")}</b><Tag>{tr("web.knowledge.always_on")}</Tag></div>
        <p>{tr("web.knowledge.keyword_hint")}</p>
        <span className="knowledge-goes"><Icon name="lock" size={13} />{tr("web.knowledge.stays_here")}</span>
      </div>
      <ModelStep kind="embedding" ctx={ctx} problem={status?.embedding.problem ?? ""} />
      <ModelStep kind="rerank" ctx={ctx} problem={status?.rerank.problem ?? ""} />
    </div>
    {listed && none && <div className="knowledge-no-model">
      <span>{tr("web.knowledge.no_models")}</span>
      <button type="button" className="button sbtn" onClick={() => ctx.openSection("models")}>{tr("web.knowledge.add_provider")}</button>
    </div>}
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
  const goes = () => {
    if (!models.length) return tr(`web.knowledge.${kind}_none`);
    return value ? tr(`web.knowledge.${kind}_goes`, { provider: providerOf(value) }) : tr(`web.knowledge.${kind}_would_go`);
  };
  return <div className={`knowledge-step ${kind}${models.length ? "" : " unavailable"}`}>
    <div className="knowledge-step-head"><b>{tr(`web.knowledge.${kind}`)}</b>
      <Switch compact label={tr(`web.knowledge.${kind}`)} checked={Boolean(value)} disabled={locked || !models.length}
        onChange={(on) => choose(on ? first : "")} /></div>
    <p>{tr(`web.knowledge.${kind}_hint`)}</p>
    {value && <Select className="field-select" matchWidth ariaLabel={tr(`web.setting.${key}`)} value={value} disabled={locked} onChange={choose}
      options={models.map((ref) => ({ value: ref, label: `${ref.split("/").at(-1)} · ${providerOf(ref)}` }))} />}
    <span className={`knowledge-goes${value ? " out" : ""}`}>{models.length > 0 && <Icon name="globe" size={13} />}{goes()}</span>
    {problem && <span className="settings-problem" role="note">{problem}</span>}
  </div>;
}
