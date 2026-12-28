import { useT } from "../../../i18n";
import { label } from "./labels";
import { KINDS, type FactKind } from "./types";

export function KindPicker({ value, onChange }: { value: FactKind; onChange: (kind: FactKind) => void }) {
  const tr = useT();
  return <div className="mem-chips" role="radiogroup" aria-label={tr("web.memory.fact.kind")}>
    {KINDS.map((kind) => <button key={kind} type="button" role="radio" aria-checked={value === kind} data-kind={kind}
      title={tr(`web.memory.kind.${kind}_hint`)} onClick={() => onChange(kind)}>{label(tr, "web.memory.kind", kind)}</button>)}
  </div>;
}
