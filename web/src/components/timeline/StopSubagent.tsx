import { useState } from "react";
import { api } from "../../api";
import { useT } from "../../i18n";
import { useSubagentScope, type SubagentInfo } from "./subagentIndex";

/** Stops running subagents of an open session; each reports back to its parent as cancelled. */
export function StopSubagents({ agents, all = false }: { agents: SubagentInfo[]; all?: boolean }) {
  const tr = useT();
  const scope = useSubagentScope();
  const [askedFor, setAskedFor] = useState("");
  const running = agents.filter((agent) => agent.status === "running");
  if (!running.length || !scope?.open) return null;
  // One that was stopped can go on, and be stopped again.
  const these = running.map((agent) => `${agent.task_id}:${agent.rounds}`).join();
  const asked = askedFor === these;
  const stop = () => {
    setAskedFor(these);
    Promise.all(running.map((agent) => api.cancelSubagent(scope.sessionId, agent.task_id)))
      .catch(() => setAskedFor(""));
  };
  const label = all ? "web.subagent.stop_all" : "web.stop";
  return <button type="button" className="text-button subagent-stop" disabled={asked} onClick={stop}>
    {tr(asked ? "web.subagent.stopping" : label)}
  </button>;
}
