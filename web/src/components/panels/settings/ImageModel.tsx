import { useT } from "../../../i18n";
import type { ModelOverview, ProviderStatus } from "../../../types";
import { promptDialog } from "../../ui/dialogs";
import { Select } from "../../ui/Select";
import { present, type Entry, type SectionContext } from "./entries";
import type { ControlProps } from "./fields";

const MODEL = "images.model";
const QUALITY = "images.quality";
const GROUP = "images";

/** Which model makes images. None by default: descriptions are sent to its provider, which bills for each image. */
export function imageEntries(ctx: SectionContext): Entry[] {
  const { runtime } = ctx;
  const overview = runtime.view?.models;
  const value = String(runtime.item(MODEL)?.value ?? "");
  // A model typed in by hand may have the choice.
  const byHand = !overview?.image_models?.includes(value);
  const quality = Boolean(value) && (byHand || Boolean(overview?.image_qualities?.[value]?.length));
  return present([
    ctx.row(MODEL, {
      advice: adviceFor(ctx, value),
      control: (props) => <ImageModelPicker {...props} value={String(props.stored ?? value)} overview={overview} />,
    }, GROUP),
    quality && ctx.row(QUALITY, {}, GROUP),
  ]);
}

function providerOf(overview: ModelOverview | undefined, ref: string): ProviderStatus | undefined {
  return overview?.providers.find((provider) => provider.id === ref.split("/")[0]);
}

/** A sign-in only stands in for chat, so image models need the key itself. */
const signedInOnly = (provider: ProviderStatus) =>
  !provider.key_set && Boolean(provider.credential) && !["api_key", "none"].includes(String(provider.credential));

function adviceFor({ tr, runtime }: SectionContext, value: string): string | undefined {
  const overview = runtime.view?.models;
  if (!overview) return undefined;
  const chosen = providerOf(overview, value);
  if (value && !chosen) return tr("web.images.no_provider", { provider: value.split("/")[0] });
  const signedIn = chosen ? [chosen].find(signedInOnly) : overview.providers.find(signedInOnly);
  if (signedIn) return tr("web.images.needs_key", { provider: signedIn.name });
  if (chosen && chosen.status !== "ready") return tr("web.images.not_ready", { provider: chosen.name });
  return value || overview.image_models?.length ? undefined : tr("web.images.no_models");
}

function ImageModelPicker({ label, value, disabled, apply, overview }: ControlProps & {
  value: string; overview: ModelOverview | undefined;
}) {
  const tr = useT();
  const listed = overview?.image_models ?? [];
  const shown = value && !listed.includes(value) ? [value, ...listed] : listed;
  const nameOf = (ref: string) => `${ref.split("/").at(-1)} · ${providerOf(overview, ref)?.name ?? ref.split("/")[0]}`;
  const byHand = async () => {
    const typed = await promptDialog({
      title: tr("web.images.by_hand"), message: tr("web.images.by_hand_hint"), initial: value,
    });
    if (typed?.trim()) apply(typed.trim());
  };
  return <Select className="field-select" matchWidth align="end" ariaLabel={label} value={value} disabled={disabled}
    onChange={(next) => apply(next || null)}
    options={[{ value: "", label: tr("web.images.off") }, ...shown.map((ref) => ({ value: ref, label: nameOf(ref) }))]}
    actions={["separator", { label: tr("web.images.by_hand"), onSelect: () => { void byHand(); } }]} />;
}
