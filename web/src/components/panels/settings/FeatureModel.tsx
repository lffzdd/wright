import type { ReactNode } from "react";
import { useT } from "../../../i18n";
import { Icon } from "../../ui/Icon";
import { Switch } from "../capability";
import type { SectionContext } from "./entries";
import { KindModelPicker, modelProblem, modelsFor } from "./kindModels";

const lastKey = (key: string) => `wright.settings.last.${key}`;
function readLast(key: string): string {
  try { return localStorage.getItem(lastKey(key)) ?? ""; } catch { return ""; }
}
function keepLast(key: string, value: string) {
  try { localStorage.setItem(lastKey(key), value); } catch { /* the first model will do */ }
}

/**
 * A card for something Wright does only with a model of its own: a switch, and once it is on, which model.
 * The setting behind both is the model; off is none. `words` are its name, hint, and who gets the text.
 */
export function FeatureModel({ ctx, setting, words, icon, problem }: {
  ctx: SectionContext; setting: string; words: string; icon: ReactNode; problem?: string;
}) {
  const tr = useT();
  const item = ctx.runtime.item(setting);
  if (!item) return null;
  const value = String(item.value ?? "");
  const listed = modelsFor(ctx, setting);
  const save = (next: string | null) => { void ctx.field.save(setting, next, "user"); };
  const last = readLast(setting);
  const first = last && !modelProblem(ctx, last) ? last : listed[0];
  const toggle = (on: boolean) => {
    if (!on) keepLast(setting, value);
    save(on ? first : null);
  };
  const id = value.split("/")[0];
  const provider = ctx.runtime.view?.models?.providers.find((one) => one.id === id)?.name ?? id;
  const wrong = value && (modelProblem(ctx, value) ?? problem);
  // Once it is on, the line under the model names who gets the text.
  const hint = value ? tr(`${words}_hint`) : `${tr(`${words}_hint`)}${tr(`${words}_when_on`)}`;
  return <div className={`feature-card${value ? "" : " off"}`} data-setting={setting}>
    <div className="feature-card-head">{icon}<h4>{tr(words)}</h4>
      {value || first
        ? <Switch label={tr(words)} checked={Boolean(value)} disabled={item.env_override} onChange={toggle} />
        : <button type="button" className="text-button" onClick={() => ctx.openSection("models", "providers")}>
          {tr("web.models.add_first")}</button>}
    </div>
    <p>{hint}</p>
    {value && <>
      <KindModelPicker ctx={ctx} setting={setting} label={tr(`web.setting.${setting}`)} value={value}
        disabled={item.env_override} apply={save} />
      <small>{tr(`${words}_goes`, { provider })}</small>
    </>}
    {wrong && <p className="role-warn" role="note"><Icon name="alert" size={12} />{wrong}</p>}
  </div>;
}
