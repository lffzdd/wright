import { useState } from "react";
import { api } from "../../api";
import { useT } from "../../i18n";
import type { BackgroundTask } from "../../types";
import { formatElapsed } from "../../numbers";
import { Icon } from "../ui/Icon";
import { useNow } from "../ui/useNow";
import { ActivityCard } from "./OverviewActivity";

function BackgroundRow({ sessionId, task, now, onLocate }: {
  sessionId: string; task: BackgroundTask; now: number; onLocate?: () => void;
}) {
  const tr = useT();
  const locateLabel = tr("web.terminal.show_call");
  const [asked, setAsked] = useState(false);
  const stop = () => {
    setAsked(true);
    // It leaves the list once it has ended; one that is still there can be asked again.
    api.stopBackground(sessionId, task.id).then(({ stopped }) => setAsked(stopped), () => setAsked(false));
  };
  return <div className="background-item">
    <span className={task.command && task.command !== task.name ? "activity-name" : "activity-name mono"}
      title={task.command ?? task.name}>{task.name}</span>
    {task.ports.map((port) => <a key={port} href={`http://localhost:${port}`} target="_blank" rel="noreferrer">
      {`localhost:${port}`}</a>)}
    {task.started_at !== null && <small>{formatElapsed(Math.max(0, now - task.started_at * 1000))}</small>}
    {onLocate && <button type="button" className="icon-button background-locate" onClick={onLocate}
      aria-label={locateLabel} title={locateLabel}><Icon name="locate" size={14} /></button>}
    <button type="button" className="text-button" disabled={asked} onClick={stop}
      aria-label={`${tr("web.stop")}: ${task.name}`}>{tr(asked ? "web.subagent.stopping" : "web.stop")}</button>
  </div>;
}

/** Commands that run on after the call that started them, such as a server. */
export function BackgroundCommands({ sessionId, tasks, locate }: {
  sessionId: string; tasks: BackgroundTask[];
  /** Scrolls the conversation to the call that started it, when that call is known. */
  locate?: (task: BackgroundTask) => (() => void) | undefined;
}) {
  const tr = useT();
  const now = useNow(true);
  return <ActivityCard icon="clock" label={tr("web.overview.background")} count={tasks.length} running={0}>
    {tasks.map((task) => <BackgroundRow key={task.id} sessionId={sessionId} task={task} now={now}
      onLocate={locate?.(task)} />)}
  </ActivityCard>;
}
