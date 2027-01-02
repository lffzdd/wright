import { CaretRight } from "@phosphor-icons/react";
import { useContext } from "react";
import { useT } from "../../i18n";
import { parseJsonOutput, RawData } from "../cards/StructuredOutput";
import { SubagentContext, type SpawnCall, type SubagentInfo } from "./subagentIndex";

/** What the call returned: its JSON when it is that, else the text; undefined before it returns. */
function callResult(call: SpawnCall | undefined): unknown {
  const text = call?.output || (typeof call?.result?.output === "string" ? call.result.output : "");
  return text ? parseJsonOutput(text) ?? text : call?.result ?? undefined;
}

/** The spawn_agent call behind a subagent: its task, its other arguments, and what it returned. */
function useSpawnCall(agent: SubagentInfo, callId = "") {
  const { calls, index } = useContext(SubagentContext);
  // One started by another subagent was called there, not in the session's own transcript.
  const call = calls?.get(callId || agent.tool_call_id)
    ?? index.get(agent.parent_id)?.tools.find((tool) => tool.call_id === agent.tool_call_id);
  const { task = agent.task, ...rest } = call?.arguments ?? (agent.title ? { title: agent.title } : {});
  return { task: String(task), params: Object.entries(rest), result: callResult(call) };
}

/** The call's arguments besides the task, and its raw result. */
export function SubagentCallData({ agent, callId }: { agent: SubagentInfo; callId?: string }) {
  const tr = useT();
  const { params, result } = useSpawnCall(agent, callId);
  return <>
    {params.length > 0 && <>
      <h5 className="subagent-section-label">{tr("web.subagent.params")}</h5>
      <dl className="so-fields">
        {params.map(([key, value]) => <div key={key} className="so-field">
          <dt>{key}</dt><dd>{typeof value === "string" ? value : JSON.stringify(value)}</dd>
        </div>)}
      </dl>
    </>}
    {result !== undefined && <RawData value={result} />}
  </>;
}

/** The delegation as it was called, folded: the whole task, the other arguments, and the raw result. */
export function SubagentCall({ agent, callId }: { agent: SubagentInfo; callId?: string }) {
  const tr = useT();
  const { task } = useSpawnCall(agent, callId);
  return <details className="subagent-call">
    <summary><CaretRight size={12} className="tool-chev" aria-hidden="true" />{tr("web.subagent.call")}</summary>
    <div className="subagent-call-body">
      <h5 className="subagent-section-label">{tr("web.subagent.task")}</h5>
      <p className="subagent-task-text">{task}</p>
      <SubagentCallData agent={agent} callId={callId} />
    </div>
  </details>;
}
