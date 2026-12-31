import type { ModelOverview, ProviderStatus } from "../../../types";
import { promptDialog } from "../../ui/dialogs";
import type { MenuEntry } from "../../ui/Menu";
import { present, type Entry, type SectionContext } from "./entries";
import { ModelRolePicker } from "./ModelRolePicker";

/** Models that do not chat, each for one use. None is chosen by default: what they work on goes to their provider. */
export type ModelKind = "image" | "transcription" | "embedding" | "rerank";
export type OtherModel = { ref: string; name: string; kind: ModelKind };

/** The settings that take a model of each kind. */
export const KIND_ROLES: Record<ModelKind, readonly string[]> = {
  image: ["images.model"],
  transcription: ["voice.model"],
  embedding: ["knowledge.embedding_model", "memory.embedding_model"],
  rerank: ["knowledge.rerank_model"],
};
export const MODEL_KINDS = Object.keys(KIND_ROLES) as ModelKind[];

const EXAMPLES: Record<ModelKind, string> = {
  image: "openai/gpt-image-2.6-flare",
  transcription: "siliconflow/Qwen/Qwen3-ASR-1.7B",
  embedding: "siliconflow/BAAI/bge-m3",
  rerank: "siliconflow/BAAI/bge-reranker-v2-m3",
};

const localImages = new Map([["cli/codex", "Codex CLI"], ["cli/agy", "Antigravity CLI"]]);

const kindOf = (key: string) => MODEL_KINDS.find((kind) => KIND_ROLES[kind].includes(key)) as ModelKind;

const listedOf = (overview: ModelOverview | undefined, kind: ModelKind) => overview?.[`${kind}_models`] ?? [];

/** Those one provider has. */
export function otherModelsOf(overview: ModelOverview | undefined, providerId: string): OtherModel[] {
  const prefix = `${providerId}/`;
  return MODEL_KINDS.flatMap((kind) => listedOf(overview, kind)
    .filter((ref) => ref.startsWith(prefix)).map((ref) => ({ ref, name: ref.slice(prefix.length), kind })));
}

/** Those that a setting can take. */
export const modelsFor = (ctx: SectionContext, key: string) => listedOf(ctx.runtime.view?.models, kindOf(key));

/** Picks the model of such a setting. `optional`: the menu can also choose none. */
export function KindModelPicker({ ctx, setting, label, value, optional = false, disabled, apply, actions = [] }: {
  ctx: SectionContext; setting: string; label: string; value: string; optional?: boolean;
  disabled: boolean; apply: (value: string | null) => void; actions?: MenuEntry[];
}) {
  const { tr } = ctx;
  const overview = ctx.runtime.view?.models;
  const kind = kindOf(setting);
  const listed = listedOf(overview, kind);
  const localName = kind === "image" ? localImages.get(value) : undefined;
  const localActions: MenuEntry[] = kind === "image" ? [
    { section: tr("web.models.image_cli") },
    ...Array.from(localImages, ([ref, name]) => ({ label: name, checked: value === ref, onSelect: () => apply(ref) })),
    "separator",
  ] : [];
  const byHand = async () => {
    const typed = await promptDialog({
      title: tr("web.models.by_hand"), message: tr("web.models.by_hand_hint", { example: EXAMPLES[kind] }), initial: value,
    });
    if (typed?.trim()) apply(typed.trim());
  };
  const noModels = overview && !listed.length ? tr("web.models.none_yet") : undefined;
  return <ModelRolePicker label={label} value={value} empty={optional ? tr("web.models.unused") : ""} off
    displayName={localName} detail={localName ? tr("web.models.image_cli") : noModels} overview={overview}
    choices={value && !localName ? [value, ...listed] : listed} none={whyNone(ctx, kind)}
    disabled={disabled} apply={apply}
    onManage={() => ctx.openSection("models", "providers")}
    actions={[...localActions, { label: tr("web.models.by_hand"), onSelect: () => { void byHand(); } }, ...actions]} />;
}

/** The row for such a setting on the Models page. */
export function kindModelEntry(ctx: SectionContext, key: string, group?: string, note?: string): Entry | null {
  const value = String(ctx.runtime.item(key)?.value ?? "");
  return ctx.row(key, {
    advice: key === "images.model" && localImages.has(value)
      ? ctx.tr("web.models.image_cli_hint") : modelProblem(ctx, value) ?? (value ? note : undefined), showMenu: false, resetInControl: true,
    control: ({ label, stored, disabled, apply, actions }) => <KindModelPicker ctx={ctx} setting={key} label={label}
      value={String(stored ?? value)} optional disabled={disabled} apply={apply} actions={actions} />,
  }, group);
}

/** The image model, and its quality where the model has a choice. */
export function imageEntries(ctx: SectionContext, group: string): Entry[] {
  const overview = ctx.runtime.view?.models;
  const value = String(ctx.runtime.item("images.model")?.value ?? "");
  // A model typed in by hand may have the choice.
  const byHand = !overview?.image_models?.includes(value);
  const quality = Boolean(value) && !localImages.has(value)
    && (byHand || Boolean(overview?.image_qualities?.[value]?.length));
  return present([kindModelEntry(ctx, "images.model", group), quality && ctx.row("images.quality", {}, group)]);
}

/** A sign-in only stands in for chat, so these models need the key itself. */
const signedInOnly = (provider: ProviderStatus) =>
  !provider.key_set && Boolean(provider.credential) && !["api_key", "none"].includes(String(provider.credential));

/** What keeps the chosen model from working. */
export function modelProblem({ tr, runtime }: SectionContext, value: string): string | undefined {
  const overview = runtime.view?.models;
  if (!overview || !value) return undefined;
  const chosen = overview.providers.find((provider) => provider.id === value.split("/")[0]);
  if (!chosen) return tr("web.models.no_provider", { provider: value.split("/")[0] });
  if (signedInOnly(chosen)) return tr("web.models.needs_key", { provider: chosen.name });
  return chosen.status === "ready" ? undefined : tr("web.models.not_ready", { provider: chosen.name });
}

/** Why there is nothing to choose, for the menu. */
function whyNone({ tr, runtime }: SectionContext, kind: ModelKind): string {
  const signedIn = runtime.view?.models?.providers.find(signedInOnly);
  return signedIn ? tr("web.models.needs_key", { provider: signedIn.name }) : tr(`web.models.none.${kind}`);
}
