import type { ToolState, UiEvent } from "./types";

export function knownNumber(value: unknown, current: number | null): number | null {
  if (value === undefined) return current;
  if (typeof value === "number" && Number.isFinite(value)) return value;
  if (typeof value === "string" && value.trim() && Number.isFinite(Number(value))) return Number(value);
  return null;
}

export function upsertTool(tools: ToolState[], payload: Record<string, unknown>): ToolState[] {
  const callId = String(payload.call_id ?? "");
  const index = tools.findIndex((tool) => tool.call_id === callId);
  const previous = index >= 0 ? tools[index] : { call_id: callId, name: String(payload.name ?? "tool") };
  const output = eventOutput(previous.output, payload);
  const next = {
    ...previous,
    ...payload,
    name: String(payload.name ?? previous.name ?? "tool"),
    output,
  } as ToolState;
  return index >= 0 ? tools.map((tool, i) => (i === index ? next : tool)) : [...tools, next];
}

export function eventOutput(previous: string | undefined, payload: Record<string, unknown>): string | undefined {
  if (payload.output === undefined) return previous;
  return `${previous ?? ""}${String(payload.output ?? "")}`;
}

export function toolResult(payload: Record<string, unknown>): Record<string, unknown> {
  // These are the fields serialized by backend ToolResult.to_dict().
  const fields = ["ok", "err", "data", "summary", "content", "artifacts", "retention", "retention_key", "display", "permission_audit"];
  const result = Object.fromEntries(fields.filter((key) => key in payload).map((key) => [key, payload[key]]));
  if (Array.isArray(result.artifacts)) {
    result.artifacts = result.artifacts.map((artifact: unknown) => artifact && typeof artifact === "object"
      ? Object.fromEntries(Object.entries(artifact).filter(([key]) => key !== "storage_path")) : artifact);
  }
  return result;
}

/** The phase a tool event moves its call to; output keeps the phase it had. */
export function toolPhase(event: UiEvent): string | undefined {
  if (event.type === "tool.output") return undefined;
  if (event.type === "tool.finished") return event.payload.ok ? "succeeded" : "failed";
  return event.type.slice("tool.".length);
}

const TURN_ENDS = new Set(["turn.completed", "turn.failed", "turn.cancelled"]);
/** Tools that only look at files, under today's names and older ones. */
const READ_ONLY = new Set(["read", "read_file", "ls", "list_directory", "glob", "grep", "code_lookup"]);

/** Whether files on disk may differ after this event, a subagent's or a background command's included. */
export function mayChangeFiles(event: UiEvent): boolean {
  if (event.type === "tool.finished") return !READ_ONLY.has(String(event.payload.name ?? ""));
  return TURN_ENDS.has(event.type) || event.type === "task.updated" || event.type === "user_command.finished";
}
