import { formatTokens } from "../../numbers";
import { present, t, type useT } from "../../i18n";
import { localizedToolLabel } from "../cards/toolKinds";
import { arg, commandNote } from "../cards/values";
import { formatElapsed } from "../../numbers";
import { formatUsd } from "../panels/settings/fields";
import { cacheShare } from "../ui/CacheRate";
import type { SubagentInfo } from "./subagentIndex";

type Tr = ReturnType<typeof useT>;

const STATUSES = new Set(["running", "completed", "failed", "cancelled", "timed_out", "rejected"]);
/** Reasons the runtime records as codes, said the way a person would. */
const REASONS: Record<string, string> = {
  "Stopped by the user": "web.subagent.reason.user_stopped",
  parent_cancelled: "web.subagent.reason.parent_cancelled",
  timeout: "web.subagent.reason.timeout",
};
const TONES: Record<string, SubagentTone> = {
  running: "running", completed: "ok", cancelled: "stopped", waiting: "warn", out_of_steps: "warn",
};

/** One word for a row's colour: `warn` needs a look but nothing broke, `stopped` was stopped on purpose. */
export type SubagentTone = "running" | "ok" | "stopped" | "warn" | "failed";

/** The runtime calls a subagent that used up its steps "failed"; only the budget and this error tell them apart. */
function ranOutOfSteps(agent: SubagentInfo) {
  return agent.status === "failed" && !agent.error_code && Boolean(agent.step_budget) && (agent.steps ?? 0) >= agent.step_budget!
    && agent.error.startsWith("Child Agent did not finish");
}

/** The status to show; one this view does not name counts as running. */
export function subagentStatus(agent: SubagentInfo): string {
  if (ranOutOfSteps(agent)) return "out_of_steps";
  const status = STATUSES.has(agent.status) ? agent.status : "running";
  return status === "running" && agent.waiting ? "waiting" : status;
}

export const subagentTone = (agent: SubagentInfo): SubagentTone => TONES[subagentStatus(agent)] ?? "failed";

/** What a call works on, short enough for one line: the command, the pattern, or the file's name. */
export function callTarget(args: Record<string, unknown> | undefined): string {
  const text = commandNote(args) || arg(args, ["command", "cmd", "pattern", "query", "regex", "symbol", "url"]);
  if (text) return text.split("\n")[0];
  return arg(args, ["path", "file", "file_path", "target", "directory"]).split(/[\\/]/).filter(Boolean).at(-1) ?? "";
}

/** What a running subagent is doing now, such as "Read routes.py". */
export function subagentActivity(agent: SubagentInfo, tr: Tr = t): string {
  const current = agent.status === "running" ? agent.tools.at(-1) : undefined;
  return current ? `${localizedToolLabel(current.name, tr)} ${callTarget(current.arguments)}`.trim() : "";
}

export function subagentSteps(agent: SubagentInfo, tr: Tr): string {
  if (!agent.steps) return "";
  return tr(agent.steps === 1 ? "web.subagent.steps_used_one" : "web.subagent.steps_used", { used: agent.steps });
}

/** How long it has run at `now` (ms), or ran in all; "" when an older record does not say. */
export function subagentElapsed(agent: SubagentInfo, now: number): string {
  const end = agent.ended_at ?? (agent.status === "running" ? now / 1000 : null);
  return agent.started_at === null || end === null ? "" : formatElapsed((end - agent.started_at) * 1000);
}

/** What a running one is at, for the line under its card: "Read routes.py · 3 steps · 12k tokens". */
export function subagentRunning(agent: SubagentInfo, tr: Tr): string {
  if (agent.status !== "running") return "";
  const tokens = agent.total_tokens ? tr("web.subagent.tokens", { count: formatTokens(agent.total_tokens) }) : "";
  return [subagentActivity(agent, tr), subagentSteps(agent, tr), tokens].filter(Boolean).join(" · ");
}

/** "3 subagents · 2 running · 1 done": `count` includes ones that have not started. */
export function subagentCounts(agents: SubagentInfo[], count: number, tr: Tr): string {
  const running = agents.filter((agent) => agent.status === "running");
  const done = agents.filter((agent) => agent.status === "completed").length;
  const states = {
    running: running.length, waiting: running.filter((agent) => agent.waiting).length, done,
    unfinished: agents.length - done - running.length,
  };
  return [
    tr(count === 1 ? "web.subagent.group.count_one" : "web.subagent.group.count", { count }),
    ...Object.entries(states).filter(([, number]) => number)
      .map(([state, number]) => tr(`web.subagent.group.${state}`, { count: number })),
  ].join(" · ");
}

/** "12k tokens · 89% cached". */
export function subagentUsage(agent: SubagentInfo, tr: Tr): string {
  const share = cacheShare(agent.cache_read_tokens ?? 0, agent.prompt_tokens ?? 0);
  return [
    agent.total_tokens ? tr("web.subagent.tokens", { count: formatTokens(agent.total_tokens) }) : "",
    share !== null && agent.cache_read_tokens ? tr("web.usage.cached", { percent: share }) : "",
  ].filter(Boolean).join(" · ");
}

/** "3 steps · 1m 05s · $0.01", beside the status in the side panel. */
export function subagentSummary(agent: SubagentInfo, tr: Tr, now: number): string {
  const cost = agent.cost_usd ? formatUsd(agent.cost_usd) : "";
  return [subagentSteps(agent, tr), subagentElapsed(agent, now), cost].filter(Boolean).join(" · ");
}

/** "3 steps · 1m 05s · 12k tokens · 89% cached · Read routes.py", for the overview's list. */
export function subagentProgress(agent: SubagentInfo, tr: Tr, now: number): string {
  return [subagentSteps(agent, tr), subagentElapsed(agent, now), subagentUsage(agent, tr), subagentActivity(agent, tr)]
    .filter(Boolean).join(" · ");
}

/** Why a subagent stopped early, in words rather than the runtime's code; empty while it runs or once it finished. */
export function stopReason(agent: SubagentInfo, tr: Tr): string {
  if (agent.status === "running" || agent.status === "completed") return "";
  if (ranOutOfSteps(agent)) return tr("web.subagent.reason.out_of_steps", { budget: agent.step_budget ?? 0 });
  const key = REASONS[agent.error.trim()];
  return key ? tr(key) : present(agent.error_code, agent.error_params, agent.error);
}

/** The final answer. One that stopped early has none: its note on work done so far is for the parent model. */
export const subagentAnswer = (agent: SubagentInfo) => (
  agent.status === "completed" ? agent.result || agent.content : ""
);
