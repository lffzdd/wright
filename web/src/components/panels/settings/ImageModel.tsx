import { useT } from "../../../i18n";
import type { ModelOverview, ProviderStatus } from "../../../types";
import { promptDialog } from "../../ui/dialogs";
import { Select } from "../../ui/Select";
import { present, type Entry, type SectionContext } from "./entries";
import type { ControlProps } from "./fields";

const MODEL = "images.model";
const QUALITY = "images.quality";
const SPEECH = "voice.model";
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
      advice: adviceFor(ctx, value, overview?.image_models, "web.images"),
      control: (props) => <ModelPicker {...props} value={String(props.stored ?? value)} overview={overview}
        listed={overview?.image_models} words="web.images" />,
    }, GROUP),
    quality && ctx.row(QUALITY, {}, GROUP),
  ]);
}

/** Which model writes down what is said. None by default: recordings are sent to its provider. */
export function speechEntries(ctx: SectionContext): Entry[] {
  const { runtime } = ctx;
  const overview = runtime.view?.models;
  const listed = overview?.transcription_models;
  const value = String(runtime.item(SPEECH)?.value ?? "");
  return present([ctx.row(SPEECH, {
    advice: adviceFor(ctx, value, listed, "web.speech"),
    control: (props) => <ModelPicker {...props} value={String(props.stored ?? value)} overview={overview}
      listed={listed} words="web.speech" />,
  }, "voice")]);
}

function providerOf(overview: ModelOverview | undefined, ref: string): ProviderStatus | undefined {
  return overview?.providers.find((provider) => provider.id === ref.split("/")[0]);
}

/** A sign-in only stands in for chat, so image and speech models need the key itself. */
const signedInOnly = (provider: ProviderStatus) =>
  !provider.key_set && Boolean(provider.credential) && !["api_key", "none"].includes(String(provider.credential));

/** `words` are the texts of this kind of model. */
function adviceFor(
  { tr, runtime }: SectionContext, value: string, listed: string[] | undefined, words: string,
): string | undefined {
  const overview = runtime.view?.models;
  if (!overview) return undefined;
  const chosen = providerOf(overview, value);
  if (value && !chosen) return tr("web.images.no_provider", { provider: value.split("/")[0] });
  const signedIn = chosen ? [chosen].find(signedInOnly) : overview.providers.find(signedInOnly);
  if (signedIn) return tr(`${words}.needs_key`, { provider: signedIn.name });
  if (chosen && chosen.status !== "ready") return tr("web.images.not_ready", { provider: chosen.name });
  return value || listed?.length ? undefined : tr(`${words}.no_models`);
}

function ModelPicker({ label, value, disabled, apply, overview, listed = [], words }: ControlProps & {
  value: string; overview: ModelOverview | undefined; listed?: string[]; words: string;
}) {
  const tr = useT();
  const shown = value && !listed.includes(value) ? [value, ...listed] : listed;
  const nameOf = (ref: string) => `${ref.split("/").at(-1)} · ${providerOf(overview, ref)?.name ?? ref.split("/")[0]}`;
  const byHand = async () => {
    const typed = await promptDialog({
      title: tr("web.images.by_hand"), message: tr(`${words}.by_hand_hint`), initial: value,
    });
    if (typed?.trim()) apply(typed.trim());
  };
  return <Select className="field-select" matchWidth align="end" ariaLabel={label} value={value} disabled={disabled}
    onChange={(next) => apply(next || null)}
    options={[{ value: "", label: tr("web.images.off") }, ...shown.map((ref) => ({ value: ref, label: nameOf(ref) }))]}
    actions={["separator", { label: tr("web.images.by_hand"), onSelect: () => { void byHand(); } }]} />;
}
