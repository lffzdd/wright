import { getLocale, t } from "../../i18n";
import type { RewindFiles, TimelineItem } from "../../types";
import { toolCategory } from "../cards/toolKinds";
import { sentText } from "./sentText";

export function formatAgo(iso?: string): string {
  if (!iso) return "";
  const then = Date.parse(iso);
  if (!Number.isFinite(then)) return "";
  const delta = Date.now() - then;
  if (delta < 45_000) return t("web.just_now");
  if (delta < 3_600_000) return `${Math.max(1, Math.round(delta / 60_000))}m`;
  if (delta < 86_400_000) return `${Math.max(1, Math.round(delta / 3_600_000))}h`;
  return `${Math.max(1, Math.round(delta / 86_400_000))}d`;
}

export type DateGroup = "today" | "week" | "month" | "older";
export const DATE_GROUPS: DateGroup[] = ["today", "week", "month", "older"];

/** Calendar days between `then` and `now` in local time (0 = same day). */
function daysBefore(then: Date, now: Date): number {
  const start = (date: Date) => new Date(date.getFullYear(), date.getMonth(), date.getDate()).getTime();
  return Math.round((start(now) - start(then)) / 86_400_000);
}

/**
 * The sidebar bucket for a session: 今天 / 最近一周 / 最近一月 / 更早. They count back from today, so that nothing
 * moves far on a Monday or the first of a month. One never saved is happening now.
 */
export function dateGroup(iso: string | undefined, now = new Date()): DateGroup {
  const timestamp = iso ? Date.parse(iso) : Number.NaN;
  if (!Number.isFinite(timestamp)) return "today";
  const then = new Date(timestamp);
  const days = daysBefore(then, now);
  if (days <= 0) return "today";
  // Under seven days, so that the weekday on a row can only be one day.
  if (days < 7) return "week";
  return days < 30 ? "month" : "older";
}

/** The time a sidebar row shows: relative today, then the day, by its name for a week and by its date after. */
export function rowTime(iso: string | undefined, now = new Date()): string {
  const timestamp = iso ? Date.parse(iso) : Number.NaN;
  if (!Number.isFinite(timestamp)) return "";
  const date = new Date(timestamp);
  const locale = getLocale() === "zh-CN" ? "zh-CN" : "en";
  switch (dateGroup(iso, now)) {
    case "today": {
      const delta = now.getTime() - timestamp;
      if (delta < 60_000) return t("web.just_now");
      if (delta < 3_600_000) return t("web.minutes_ago", { count: Math.floor(delta / 60_000) });
      return t("web.hours_ago", { count: Math.floor(delta / 3_600_000) });
    }
    case "week": return daysBefore(date, now) === 1 ? t("web.yesterday")
      : date.toLocaleDateString(locale, { weekday: "short" });
    default: return date.toLocaleDateString(locale, date.getFullYear() === now.getFullYear() ? { month: "short", day: "numeric" } : { year: "numeric", month: "short", day: "numeric" });
  }
}

/** The day and the clock, however long ago. */
export function fullTime(iso: string | undefined, now = new Date()): string {
  const date = new Date(iso ?? Number.NaN);
  if (Number.isNaN(date.getTime())) return "";
  return date.toLocaleString(getLocale() === "zh-CN" ? "zh-CN" : "en", {
    year: date.getFullYear() === now.getFullYear() ? undefined : "numeric",
    month: "short", day: "numeric", hour: "2-digit", minute: "2-digit", hour12: false,
  });
}

export function isToday(iso?: string): boolean {
  if (!iso) return false;
  const timestamp = Date.parse(iso);
  if (!Number.isFinite(timestamp)) return false;
  const date = new Date(timestamp);
  const now = new Date();
  return date.toDateString() === now.toDateString();
}

/** The session's goal, or nothing while it still has the label every session starts with. */
export function givenGoal(session: { user_goal?: string }): string {
  const goal = session.user_goal?.trim() ?? "";
  return goal === "(interactive session)" ? "" : goal;
}

export function sessionTitle(session: { session_id: string; user_goal?: string }, tr: typeof t): string {
  return givenGoal(session) || tr("web.session_label", { id: session.session_id.slice(0, 6) });
}

type Listed = { session_id: string; user_goal?: string; pending_interactions?: number };

/** The session a queued one waits for, or nothing when it does not wait or the list does not have it. */
export function holderOf(
  sessions: Listed[], waiting: { execution?: string; queue_name?: string }, open: (id: string) => unknown, tr: typeof t,
) {
  const found = waiting.execution === "queued" && sessions.find((session) => session.session_id === waiting.queue_name);
  if (!found) return undefined;
  return {
    title: sessionTitle(found, tr), needsYou: Boolean(found.pending_interactions),
    open: () => { open(found.session_id); },
  };
}

/** Keep the last few segments of a long path: `/a/b/c/d/e` -> `…/c/d/e`. */
export function shortPath(path: string, keep = 3): string {
  const parts = path.split(/[\\/]/).filter(Boolean);
  if (parts.length <= keep) return path;
  return `…/${parts.slice(-keep).join("/")}`;
}

/** The conversation's messages as Markdown; tool calls and reasoning are left out. */
export function conversationMarkdown(title: string, timeline: TimelineItem[], tr: typeof t): string {
  const blocks = [`# ${title}`];
  for (const item of timeline) {
    const text = item.role === "user" ? sentText(item.text ?? "", item.quotes) : item.text?.trim();
    if (item.kind !== "text" || !text) continue;
    const speaker = item.role === "user" ? tr("web.you") : "Wright";
    blocks.push(`## ${speaker}`, text);
  }
  return `${blocks.join("\n\n")}\n`;
}

/** Turns a title into a file name that every desktop OS accepts. */
export function markdownFileName(title: string): string {
  // Control characters become spaces too; runs of spaces collapse below.
  const printable = Array.from(title, (char) => char.charCodeAt(0) < 0x20 ? " " : char).join("");
  const base = printable.replace(/[\\/:*?"<>|]+/g, " ").replace(/\s+/g, " ").trim().slice(0, 80);
  return `${base || "conversation"}.md`;
}

export type RewindImpact = { files: string[]; shell: boolean };

const REWIND_REASON_KEYS: Record<string, string> = {
  "A part of the conversation that stays may have changed it too.": "web.rewind_reason.kept_turn",
  "Recorded by an older version of Wright, without the contents before this turn.": "web.rewind_reason.legacy_record",
  "It changed while a background command ran, so the edit may be yours; undo would lose it.": "web.rewind_reason.background_command",
  "Changed outside this conversation as well; restoring would lose those edits.": "web.rewind_reason.changed_outside",
  "Already committed.": "web.rewind_reason.already_committed",
  "Binary or large files are not kept for undo.": "web.rewind_reason.binary_or_large",
  "Its earlier contents were not kept.": "web.rewind_reason.missing_snapshot",
  "The other path of this rename cannot be restored.": "web.rewind_reason.half_rename",
};

/** Translates known server rewind block reasons while keeping unknown reasons verbatim. */
export function localizeRewindReason(reason: string, tr: typeof t = t): string {
  const key = REWIND_REASON_KEYS[reason];
  return key ? tr(key) : reason;
}

/** What the turns from a message on did: files their edits touched, and shell commands. */
export function rewindImpact(timeline: TimelineItem[], messageId: string): RewindImpact {
  const start = timeline.findIndex((item) => item.id === messageId);
  const files = new Set<string>();
  const dropped = start < 0 ? [] : timeline.slice(start);
  let shell = false;
  for (const item of dropped) {
    const category = item.kind === "tool" || item.kind === "edit" || item.kind === "shell"
      ? toolCategory(item.name || item.kind, item.kind)
      : null;
    if (category === "commands" || category === "background") shell = true;
    if (category !== "edits") continue;
    const args = item.arguments ?? {};
    const path = ["path", "file_path", "file"].map((key) => args[key]).find((value) => typeof value === "string" && value);
    if (typeof path === "string") files.add(path);
  }
  return { files: [...files], shell };
}

export type RewindDisplay = {
  restored: Array<{ path: string; action: "restore" | "delete"; during?: string }>;
  blocked: Array<{ path: string; reason: string }>;
  hasDuring: boolean;
  shell: boolean;
};

/** Structured entries for the rewind dialog, keeping paths and block reasons distinct. */
export function rewindEntries(impact: RewindImpact, plan: RewindFiles, tr: typeof t = t): RewindDisplay {
  const restored = plan.files
    .filter((file): file is typeof file & { action: "restore" | "delete" } =>
      file.action === "restore" || file.action === "delete")
    .map((file) => ({ path: file.path, action: file.action, during: file.during }));
  const known = (path: string) => plan.files.some((file) => path === file.path || path.endsWith(`/${file.path}`));
  const blocked = [
    ...plan.files
      .filter((file) => file.action === "blocked")
      .map((file) => ({ path: file.path, reason: localizeRewindReason(file.reason, tr) })),
    ...impact.files
      .filter((path) => !known(path))
      .map((path) => ({ path, reason: tr("web.rewind_unknown") })),
  ];
  return { restored, blocked, hasDuring: restored.some((file) => Boolean(file.during)), shell: impact.shell };
}

/** The text of the rewind dialog, and whether there is any file to restore. */
export function rewindNotes(impact: RewindImpact, plan: RewindFiles): { message: string; restorable: boolean } {
  const entries = rewindEntries(impact, plan, t);
  const created = (path: string) => t("web.rewind_deleted", { path });
  const restored = entries.restored.map((file) => (file.action === "delete" ? created(file.path) : file.path)
    + (file.during ? t("web.rewind_during", { command: file.during }) : ""));
  const left = entries.blocked.map((file) => `${file.path} (${file.reason})`);
  const message = [
    t("web.rewind_help"),
    restored.length ? [t("web.rewind_restored"), ...restored].join("\n") : "",
    entries.hasDuring ? t("web.rewind_yours") : "",
    left.length ? [t("web.rewind_left"), ...left].join("\n") : "",
    entries.shell ? t("web.rewind_shell") : "",
  ].filter(Boolean).join("\n\n");
  return { message, restorable: entries.restored.length > 0 };
}
