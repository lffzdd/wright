import type { CatalogModelInfo, RuntimeSetting } from "../../../types";
import type { RuntimeSettingsState } from "./useRuntimeSettings";

/** What someone put right about a model: its context window, and its price as input, output and cache reads. */
export type ModelNumbers = { tokens: string; prices: [string, string, string] };

const LIMITS = "llm.context_limits";
const PRICES = "llm.prices";

const listOf = (value: unknown) => (Array.isArray(value) ? value.map(String) : []);
const nameOf = (entry: string) => entry.split("=", 1)[0].trim().toLowerCase();
const valueOf = (entry = "") => entry.slice(entry.indexOf("=") + 1).trim();
const isNumber = (text: string) => /^\d+(\.\d+)?$/.test(text);

/** The file whose list counts: the project's where it has one. */
function fileOf(item: RuntimeSetting | undefined) {
  const project = listOf(item?.project_value).length > 0;
  return { scope: project ? "project" as const : "user" as const,
    entries: listOf(project ? item?.project_value : item?.user_value) };
}

/** An entry may name the model with its provider or without. */
function entryOf(entries: string[], model: CatalogModelInfo): string | undefined {
  const own = `${model.provider}/${model.name}`.toLowerCase();
  const bare = model.name.toLowerCase();
  return entries.find((entry) => nameOf(entry) === own) ?? entries.find((entry) => nameOf(entry) === bare);
}

export function correctedNumbers(runtime: RuntimeSettingsState, model: CatalogModelInfo): ModelNumbers {
  const read = (key: string) => valueOf(entryOf(fileOf(runtime.item(key)).entries, model));
  const [input = "", output = "", cache = ""] = read(PRICES).split("/").map((part) => part.trim());
  return { tokens: read(LIMITS), prices: [input, output, cache] };
}

/** Why these cannot be saved, as the key of a message; empty when they can. */
export function problemWith({ tokens, prices: [input, output, cache] }: ModelNumbers): string {
  if (tokens && !(/^\d+$/.test(tokens) && Number(tokens) > 0)) return "web.entries.need_tokens";
  if (!input && !output && !cache) return "";
  return isNumber(input) && isNumber(output) && (!cache || isNumber(cache)) ? "" : "web.entries.need_price";
}

export async function saveNumbers(
  runtime: RuntimeSettingsState, model: CatalogModelInfo, next: ModelNumbers,
): Promise<boolean> {
  const before = correctedNumbers(runtime, model);
  const write = async (key: string, name: string, value: string, was: string) => {
    if (value === was) return true;
    const { scope, entries } = fileOf(runtime.item(key));
    const old = entryOf(entries, model);
    const kept = entries.filter((entry) => entry !== old);
    if (value) kept.push(`${name}=${value}`);
    return runtime.save(key, kept.length ? kept : null, scope);
  };
  const priced = ({ prices }: ModelNumbers) => prices.filter(Boolean).join("/");
  // A window is looked up by the name requests go by, a price by the provider and the name.
  return await write(LIMITS, model.ref, next.tokens, before.tokens)
    && write(PRICES, `${model.provider}/${model.name}`, priced(next), priced(before));
}
