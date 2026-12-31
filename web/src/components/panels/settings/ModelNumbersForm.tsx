import { useState, type FormEvent } from "react";
import { useT } from "../../../i18n";
import type { CatalogModelInfo } from "../../../types";
import { isImeComposing } from "../../ui/keyboard";
import { Field } from "../shared";
import type { SectionContext } from "./entries";
import { correctedNumbers, problemWith, saveNumbers, type ModelNumbers } from "./modelNumbers";
import { parseTokens } from "./TokenAmount";

/** Puts right what is known about one model. An empty field goes by what the provider and the lists say. */
export function ModelNumbersForm({ ctx, model, onDone }: {
  ctx: SectionContext; model: CatalogModelInfo; onDone: () => void;
}) {
  const tr = useT();
  const [numbers, setNumbers] = useState<ModelNumbers>(() => correctedNumbers(ctx.runtime, model));
  const [pending, setPending] = useState(false);
  const [problem, setProblem] = useState("");
  const { tokens, prices } = numbers;
  const setPrice = (index: number, value: string) => setNumbers({
    ...numbers, prices: prices.map((old, at) => (at === index ? value : old)) as ModelNumbers["prices"] });
  const submit = (event: FormEvent) => {
    event.preventDefault();
    const next: ModelNumbers = {
      tokens: tokens.trim() && String(parseTokens(tokens)), prices: prices.map((text) => text.trim()) as ModelNumbers["prices"] };
    const wrong = problemWith(next);
    setProblem(wrong);
    if (wrong || pending) return;
    setPending(true);
    void saveNumbers(ctx.runtime, model, next).then((ok) => { setPending(false); if (ok) onDone(); });
  };
  const known = model.price;
  const placeholders = [known?.input, known?.output, undefined];
  return <form className="model-numbers" aria-busy={pending} onSubmit={submit} onKeyDown={(event) => {
    if (isImeComposing(event) || event.key !== "Escape") return;
    event.preventDefault();
    event.stopPropagation();
    onDone();
  }}>
    <Field label={tr("web.models.numbers.window")}>
      <input value={tokens} autoFocus placeholder={model.context_window ? String(model.context_window) : "200000"}
        onChange={(event) => setNumbers({ ...numbers, tokens: event.target.value })} />
    </Field>
    {(["input", "output", "cache_read"] as const).map((kind, index) => <Field key={kind} label={tr(`web.entries.${kind}`)}>
      <input inputMode="decimal" value={prices[index]}
        placeholder={kind === "cache_read" ? tr("web.entries.optional") : String(placeholders[index] ?? "")}
        onChange={(event) => setPrice(index, event.target.value)} />
    </Field>)}
    <div className="model-numbers-end">
      <span className={problem ? "form-error" : "hint"} role={problem ? "alert" : undefined}>
        {tr(problem || "web.models.numbers.hint")}</span>
      <button type="button" className="button sbtn" onClick={onDone}>{tr("web.cancel")}</button>
      <button type="submit" className="button sbtn primary" disabled={pending}>{tr("web.save")}</button>
    </div>
  </form>;
}
