import type { Entry, SectionContext } from "./entries";
import { Select } from "../../ui/Select";

const KEY = "memory.embedding_model";

/** Which model finds memories by meaning. None by default: choosing one sends memories to its provider. */
export function memoryByMeaning(ctx: SectionContext): Entry | null {
  const { tr, runtime } = ctx;
  const listed = runtime.view?.models?.embedding_models ?? [];
  const nameOf = (ref: string) => {
    const [id] = ref.split("/");
    const provider = runtime.view?.models?.providers.find((item) => item.id === id)?.name ?? id;
    return `${ref.split("/").at(-1)} · ${provider}`;
  };
  return ctx.row(KEY, {
    advice: runtime.view?.models && !listed.length ? tr("web.memory.by_meaning.no_models") : undefined,
    control: ({ label, stored, disabled, apply }) => {
      const value = String(stored ?? runtime.item(KEY)?.value ?? "");
      const missing = value && !listed.includes(value)
        ? [{ value, label: nameOf(value), hint: tr("web.memory.by_meaning.gone") }] : [];
      return <Select className="field-select" matchWidth align="end" ariaLabel={label} value={value}
        disabled={disabled || (!value && !listed.length)} onChange={(next) => apply(next || null)}
        options={[
          { value: "", label: tr("web.memory.by_meaning.off") }, ...missing,
          ...listed.map((ref) => ({ value: ref, label: nameOf(ref) })),
        ]} />;
    },
  }, "memory");
}
