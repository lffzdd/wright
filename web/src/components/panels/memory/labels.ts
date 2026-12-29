import { getLocale, type useT } from "../../../i18n";
import type { Space } from "./types";

type Tr = ReturnType<typeof useT>;

/** A label that falls back to the raw value when no translation exists. */
export function label(tr: Tr, prefix: string, value: string): string {
  const key = `${prefix}.${value}`;
  const text = tr(key);
  return text === key ? value : text;
}

export function spaceName(tr: Tr, spaceId: string, spaces: Space[] = []): string {
  if (spaceId === "global") return tr("web.memory.space.global");
  if (spaceId.startsWith("repo:")) return tr("web.memory.space.project");
  const found = spaces.find((item) => item.id === spaceId);
  return found?.name || spaceId.replace(/^personal:/, "");
}

const DAY = 86_400_000;

/** "just now", "3 hours ago", "2 days ago", else a short date. */
export function relativeTime(tr: Tr, iso: string, now = Date.now()): string {
  const at = Date.parse(iso);
  if (!Number.isFinite(at)) return "";
  const diff = now - at;
  if (diff < 60_000) return tr("web.memory.time.now");
  if (diff < 3_600_000) return tr("web.memory.time.minutes", { count: Math.floor(diff / 60_000) });
  if (diff < DAY) return tr("web.memory.time.hours", { count: Math.floor(diff / 3_600_000) });
  if (diff < 7 * DAY) return tr("web.memory.time.days", { count: Math.floor(diff / DAY) });
  return new Date(at).toLocaleDateString(getLocale(), { year: new Date(at).getFullYear() === new Date(now).getFullYear() ? undefined : "numeric", month: "short", day: "numeric" });
}

/** The day heading an episode or change is grouped under. */
export function dayHeading(tr: Tr, iso: string, now = new Date()): string {
  const at = new Date(iso);
  if (Number.isNaN(at.getTime())) return "";
  const start = (date: Date) => new Date(date.getFullYear(), date.getMonth(), date.getDate()).getTime();
  const days = Math.round((start(now) - start(at)) / DAY);
  if (days === 0) return tr("web.memory.time.today");
  if (days === 1) return tr("web.memory.time.yesterday");
  return at.toLocaleDateString(getLocale(), { year: at.getFullYear() === now.getFullYear() ? undefined : "numeric", month: "long", day: "numeric", weekday: "short" });
}

/** Case-insensitive match of every whitespace-separated word. */
export function matches(query: string, ...texts: Array<string | undefined>): boolean {
  const words = query.toLowerCase().split(/\s+/).filter(Boolean);
  if (!words.length) return true;
  const haystack = texts.filter(Boolean).join("\n").toLowerCase();
  return words.every((word) => haystack.includes(word));
}

/** A commit sha or PR URL, shortened for a chip. */
export function linkLabel(kind: "commits" | "prs", value: string): string {
  if (kind === "commits") return value.slice(0, 7);
  const match = /\/([^/]+)\/pull\/(\d+)/.exec(value);
  return match ? `${match[1]}#${match[2]}` : value;
}

/** Markdown as one line of plain words, for a list. */
export function plainText(markdown: string): string {
  return markdown
    .replace(/^[ \t]*(?:```|~~~).*$/gm, "")
    .replace(/^[ \t]*\|?(?:[ \t]*:?-{2,}:?[ \t]*\|)+[ \t]*:?-*:?[ \t]*$/gm, "")
    .replace(/^[ \t]*\|(.*)\|[ \t]*$/gm, (_, cells: string) => cells.split("|").map((cell) => cell.trim()).filter(Boolean).join("，"))
    .replace(/^[ \t]*(?:#{1,6}|>|[-*+]|\d+[.)])[ \t]+/gm, "")
    .replace(/!?\[([^\]]*)\]\([^)]*\)/g, "$1")
    .replace(/(\*\*|__)(?=\S)(.+?)\1/g, "$2")
    .replace(/(^|[^\w*])\*(?=\S)([^*\n]+?)\*(?![\w*])/g, "$1$2")
    .replace(/`+([^`\n]+)`+/g, "$1")
    .replace(/\s+/g, " ")
    .trim();
}

/** A full date, with the year when it is not this one. */
export function shortDate(iso: string, now = new Date()): string {
  const at = new Date(iso);
  if (Number.isNaN(at.getTime())) return "";
  const year = at.getFullYear() === now.getFullYear() ? undefined : "numeric";
  return at.toLocaleDateString(getLocale(), { year, month: "short", day: "numeric" });
}
