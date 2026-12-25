import type { TimelineItem, UiEvent, ViewState } from "./types";

/** Folds the shell command the person runs with `!`, as `DisplayFold._fold_user_command` does on the server. */
export function applyOwnCommand(state: ViewState, event: UiEvent): ViewState {
  const { payload } = event;
  const id = String(payload.id ?? "");
  const timeline = state.timeline ?? [];
  if (event.type === "user_command.started") {
    const item: TimelineItem = { id, kind: "command", command: String(payload.command ?? ""), status: "running", output: "" };
    const queued = state.queued_commands.filter((entry) => entry.command_id !== payload.command_id);
    return {
      ...state, timeline: [...timeline.filter((old) => old.id !== id), item],
      queued_commands: queued, queue_depth: queued.length,
    };
  }
  if (event.type === "user_command.output") {
    const piece = String(payload.piece ?? "");
    return { ...state, timeline: timeline.map((old) => (old.id === id ? { ...old, output: (old.output ?? "") + piece } : old)) };
  }
  const ended = payload as unknown as TimelineItem;
  return {
    ...state,
    timeline: timeline.some((old) => old.id === id)
      ? timeline.map((old) => (old.id === id ? ended : old))
      : [...timeline, ended],
  };
}
