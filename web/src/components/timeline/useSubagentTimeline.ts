import { useEffect, useState } from "react";
import { api } from "../../api";
import type { SubagentTimeline } from "../../types";
import { useSubagentScope, type SubagentInfo } from "./subagentIndex";

/**
 * What one subagent did, from the server: read live while it runs, or kept with the
 * session once it ends. Loaded when wanted, and again when the subagent ends so the
 * kept copy replaces what streamed in. `fresh` reads it again when it changes.
 */
export function useSubagentTimeline(agent: SubagentInfo, wanted: boolean, fresh = 0) {
  const scope = useSubagentScope();
  const [data, setData] = useState<SubagentTimeline | null>(null);
  const [failed, setFailed] = useState(false);
  const ended = agent.status !== "running";
  const sessionId = scope?.sessionId;
  const projectId = scope?.projectId;
  useEffect(() => {
    if (!wanted || !sessionId) return;
    let current = true;
    api.subagentTimeline(sessionId, agent.task_id, projectId)
      .then((result) => { if (current) { setData(result); setFailed(false); } })
      .catch(() => { if (current) setFailed(true); });
    return () => { current = false; };
  }, [wanted, sessionId, projectId, agent.task_id, agent.rounds, ended, fresh]);
  return { data, failed };
}
