import { REASONING_EFFORTS, type ReasoningEffort, type RuntimeSettingsView, type SessionSummary } from "../../types";
import { resolveCatalogModel } from "../panels/settings/modelCatalog";

/** The reasoning effort of a conversation, and what its model can be set to. */
export type Effort = {
  current: ReasoningEffort;
  levels: ReasoningEffort[];
  /** The model's own level, empty when its provider does not publish it. */
  standard: ReasoningEffort | "";
};

export function effortOf(session: SessionSummary): Effort | undefined {
  const levels = session.effort_levels ?? [];
  if (!session.takes_effort || !levels.length) return undefined;
  return { current: session.reasoning_effort ?? "default", levels, standard: session.default_effort ?? "" };
}

/** The level a model works at when it lacks the one asked for: the next lower one, else its lowest. */
function nearest(effort: ReasoningEffort, levels: ReasoningEffort[]): ReasoningEffort {
  if (effort === "default" || levels.includes(effort)) return effort;
  const at = REASONING_EFFORTS.indexOf(effort);
  const reasoning = levels.filter((level) => level !== "none");
  return reasoning.filter((level) => REASONING_EFFORTS.indexOf(level) < at).at(-1) ?? reasoning[0] ?? "default";
}

/** The effort of a conversation that is not created yet: `chosen` here, else the setting. */
export function draftEffort(
  view: RuntimeSettingsView | null | undefined, model = "", chosen?: ReasoningEffort,
): Effort | undefined {
  const row = resolveCatalogModel(view?.models, model);
  if (!row?.efforts?.length) return undefined;
  const setting = view?.settings.find((item) => item.key === "llm.reasoning_effort")?.value;
  const wanted = chosen ?? REASONING_EFFORTS.find((level) => level === setting) ?? "default";
  return { current: nearest(wanted, row.efforts), levels: row.efforts, standard: row.default_effort ?? "" };
}

/** What changes with a session's model. */
export function modelFields({ model, takes_effort, effort_levels, default_effort, reasoning_effort }: SessionSummary) {
  return { model, takes_effort, effort_levels, default_effort, reasoning_effort };
}
