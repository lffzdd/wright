/** Small readers for loosely typed tool arguments and results. */

import { present } from "../../i18n";

export function textOf(value: unknown): string {
  if (typeof value === "string") return value;
  if (typeof value === "number" || typeof value === "boolean") return String(value);
  return "";
}

/** The first of `keys` that holds text. */
export function arg(record: Record<string, unknown> | undefined, keys: string[]): string {
  if (!record) return "";
  for (const key of keys) {
    const value = textOf(record[key]);
    if (value) return value;
  }
  return "";
}

export function asRecord(value: unknown): Record<string, unknown> | null {
  return value && typeof value === "object" && !Array.isArray(value) ? value as Record<string, unknown> : null;
}

export function formatSize(size: number): string {
  if (size < 1024) return `${size} B`;
  // Just under a megabyte would round to 1024.0 KB.
  if (size < 1023.95 * 1024) return `${(size / 1024).toFixed(1)} KB`;
  return `${(size / (1024 * 1024)).toFixed(1)} MB`;
}

/** Why a call failed, in the interface language when ToolResult.display names a known failure, else `error`. */
export function failureText(display: unknown, error: string): string {
  const failure = asRecord(asRecord(display)?.error);
  return present(textOf(failure?.code), asRecord(failure?.params) as Record<string, string> | undefined, error);
}

/** What the call was about, where only its result can say it: its arguments hold just an id. */
export function resultSubject(name: string, data: unknown, display: unknown): string {
  const text = name === "shell_output" || name === "shell_kill"
    ? (data as { description?: unknown } | null | undefined)?.description
    : (display as { subject?: unknown } | null | undefined)?.subject;
  return typeof text === "string" ? text.replace(/\s+/g, " ").trim() : "";
}

/** The address a web request goes to, with what it does there unless it only reads. */
export function webSubject(args?: Record<string, unknown>): string {
  const method = arg(args, ["method"]).toUpperCase();
  const url = arg(args, ["url"]);
  return url && method && method !== "GET" ? `${method} ${url}` : url;
}

/** The agent's own words for a long command, such as an inline script; empty when it gave none. */
export function commandNote(args?: Record<string, unknown>): string {
  return arg(args, ["command", "cmd"]) ? arg(args, ["description"]).replace(/\s+/g, " ") : "";
}
