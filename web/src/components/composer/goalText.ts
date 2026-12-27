import { getLocale } from "../../i18n";
import { formatElapsed, formatTokens } from "../../numbers";
import type { SessionGoal } from "../../types";

type Translate = (key: string, values?: Record<string, string | number>) => string;

function clockTime(seconds: number): string {
  const date = new Date(seconds * 1000);
  const time = { hour: "2-digit", minute: "2-digit" } as const;
  return date.toDateString() === new Date().toDateString()
    ? date.toLocaleTimeString(getLocale(), time)
    : date.toLocaleString(getLocale(), { month: "short", day: "numeric", ...time });
}

/** How a goal stands, in a few words. */
export function goalState(goal: SessionGoal, tr: Translate): string {
  if (goal.status === "active") return tr(goal.judging ? "web.goal.state.judging" : "web.goal.state.active");
  const name = goal.status === "waiting" && goal.code === "usage_limit" ? "usage_wait" : goal.code;
  return tr(`web.goal.state.${name}`, { time: goal.resume_at ? clockTime(goal.resume_at) : "" });
}

/** What it took so far, and the limits it has. */
export function goalProgress(goal: SessionGoal, tr: Translate): string {
  if (!goal.turns) return goal.max_turns ? tr("web.goal.up_to", { limit: goal.max_turns }) : "";
  const turns = goal.max_turns
    ? tr("web.goal.turns_of", { count: goal.turns, limit: goal.max_turns })
    : tr(goal.turns === 1 ? "web.goal.turns_one" : "web.goal.turns", { count: goal.turns });
  const tokens = formatTokens(goal.tokens) + (goal.max_tokens ? ` / ${formatTokens(goal.max_tokens)}` : "");
  return [turns, formatElapsed(goal.seconds * 1000), `${tokens} tokens`].join(" · ");
}
