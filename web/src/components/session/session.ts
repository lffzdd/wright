import { getLocale, t } from "../../i18n";
import type { RewindFiles, TimelineItem } from "../../types";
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

export type DateGroup = "today" | "yesterday" | "week" | "month" | "older";
export const DATE_GROUPS: DateGroup[] = ["today", "yesterday", "week", "month", "older"];

/** Calendar days between `then` and `now` in local time (0 = same day). */
function daysBefore(then: Date, now: Date): number {
  const start = (date: Date) => new Date(date.getFullYear(), date.getMonth(), date.getDate()).getTime();
  return Math.round((start(now) - start(then)) / 86_400_000);
}

/**
 * The sidebar bucket for a session, as the reference groups them: 今天 / 昨天 /
 * 本周 (calendar week from Monday) / 本月 / 更早. One never saved is happening now.
 */
export function dateGroup(iso: string | undefined, now = new Date()): DateGroup {
  const timestamp = iso ? Date.parse(iso) : Number.NaN;
  if (!Number.isFinite(timestamp)) return "today";
  const then = new Date(timestamp);
  const days = daysBefore(then, now);
  if (days <= 0) return "today";
  if (days === 1) return "yesterday";
  const sinceMonday = (now.getDay() + 6) % 7;
  if (days <= sinceMonday) return "week";
  if (then.getFullYear() === now.getFullYear() && then.getMonth() === now.getMonth()) return "month";
  return "older";
}

/** The time a sidebar row shows: relative today, then clock, weekday or date as it ages. */
export function rowTime(iso: string | undefined, now = new Date()): string {
  const timestamp = iso ? Date.parse(iso) : Number.NaN;
  if (!Number.isFinite(timestamp)) return "";
  const date = new Date(timestamp);
  const locale = getLocale() === "zh-CN" ? "zh-CN" : "en";
  const clock = () => date.toLocaleTimeString(locale, { hour: "2-digit", minute: "2-digit", hour12: false });
  switch (dateGroup(iso, now)) {
    case "today": {
      const delta = now.getTime() - timestamp;
      if (delta < 60_000) return t("web.just_now");
      if (delta < 3_600_000) return t("web.minutes_ago", { count: Math.floor(delta / 60_000) });
      return t("web.hours_ago", { count: Math.floor(delta / 3_600_000) });
    }
    case "yesterday": return t("web.yesterday_at", { time: clock() });
    case "week": return date.toLocaleDateString(locale, { weekday: "short" });
    default: return date.toLocaleDateString(locale, date.getFullYear() === now.getFullYear() ? { month: "short", day: "numeric" } : { year: "numeric", month: "short", day: "numeric" });
  }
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

/** The title of the session with this id, or nothing when the list does not have it. */
export function titleOf(sessions: { session_id: string; user_goal?: string }[], id: string | undefined, tr: typeof t) {
  const found = sessions.find((session) => session.session_id === id);
  return found && sessionTitle(found, tr);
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
    const text = item.role === "user" ? sentText(item.text ?? "") : item.text?.trim();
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

type RewindImpact = { files: string[]; shell: boolean };

/** What the turns from a message on did: files their edits touched, and shell commands. */
export function rewindImpact(timeline: TimelineItem[], messageId: string): RewindImpact {
  const start = timeline.findIndex((item) => item.id === messageId);
  const files = new Set<string>();
  const dropped = start < 0 ? [] : timeline.slice(start);
  for (const item of dropped) {
    if (item.kind !== "edit") continue;
    const args = item.arguments ?? {};
    const path = ["path", "file_path", "file"].map((key) => args[key]).find((value) => typeof value === "string" && value);
    if (typeof path === "string") files.add(path);
  }
  return {
    files: [...files],
    shell: dropped.some((item) => item.kind === "shell"),
  };
}

/** The text of the rewind dialog, and whether there is any file to restore. */
export function rewindNotes(impact: RewindImpact, plan: RewindFiles): { message: string; restorable: boolean } {
  const back = plan.files.filter((file) => file.action === "restore" || file.action === "delete");
  const blocked = plan.files.filter((file) => file.action === "blocked");
  const known = (path: string) => plan.files.some((file) => path === file.path || path.endsWith(`/${file.path}`));
  const left = [
    ...blocked.map((file) => `${file.path} (${file.reason})`),
    ...impact.files.filter((path) => !known(path)).map((path) => `${path} (${t("web.rewind_unknown")})`),
  ];
  const created = (path: string) => t("web.rewind_deleted", { path });
  const restored = back.map((file) => (file.action === "delete" ? created(file.path) : file.path)
    + (file.during ? t("web.rewind_during", { command: file.during }) : ""));
  const message = [
    t("web.rewind_help"),
    restored.length ? [t("web.rewind_restored"), ...restored].join("\n") : "",
    back.some((file) => file.during) ? t("web.rewind_yours") : "",
    left.length ? [t("web.rewind_left"), ...left].join("\n") : "",
    impact.shell ? t("web.rewind_shell") : "",
  ].filter(Boolean).join("\n\n");
  return { message, restorable: back.length > 0 };
}
