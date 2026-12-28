import { MagnifyingGlass, X } from "@phosphor-icons/react";
import { useT } from "../../i18n";
import { isImeComposing } from "./keyboard";

/** A search field that Escape empties first. */
export function SearchBox({ label, value, onChange }: {
  label: string; value: string; onChange: (value: string) => void;
}) {
  const tr = useT();
  return <label className="search-box">
    <MagnifyingGlass size={14} aria-hidden="true" />
    <input type="search" aria-label={label} placeholder={label} value={value} onChange={(event) => onChange(event.target.value)}
      onKeyDown={(event) => {
        if (isImeComposing(event) || event.key !== "Escape" || !value) return;
        event.preventDefault();
        event.stopPropagation();
        onChange("");
      }} />
    {value && <button type="button" className="search-box-clear" aria-label={tr("web.search_clear")}
      onClick={() => onChange("")}><X size={12} /></button>}
  </label>;
}
