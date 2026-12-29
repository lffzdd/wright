import { formatDuration, formatTokens } from "../../numbers";
import { CaretLeft, CaretRight } from "@phosphor-icons/react";
import { useCallback, useEffect, useMemo, useState } from "react";
import { api } from "../../api";
import { useT } from "../../i18n";
import type { RecordedRequest } from "../../types";
import { CacheRate } from "../ui/CacheRate";
import { ContextRequestDialog } from "./ContextRequest";

type Usage = NonNullable<NonNullable<RecordedRequest["response"]>["usage"]>;

/** What one request used: input and how much of it was cached, output and its reasoning, and cost. */
function RequestUsage({ usage }: { usage: Usage }) {
  const tr = useT();
  const input = usage.prompt_tokens ?? 0;
  const output = usage.completion_tokens ?? 0;
  const reasoning = usage.reasoning_tokens ?? 0;
  const priced = !usage.unpriced_requests && typeof usage.cost_usd === "number";
  return <span className="req-usage">
    <span>{tr("web.requests.input", { count: formatTokens(input) })}</span>
    <CacheRate cached={usage.cache_read_tokens ?? 0} input={input} requests={1} />
    <span>{tr("web.requests.output", { count: formatTokens(output) })}</span>
    {reasoning > 0 && <span>{tr("web.usage.reasoning", { count: formatTokens(reasoning) })}</span>}
    {priced && <span>{usage.cost_usd ? `$${usage.cost_usd.toFixed(4)}` : tr("web.context.no_charge")}</span>}
  </span>;
}

/** What the model sent back for one request: thinking, text and tool calls. */
function Reply({ response, model }: { response: NonNullable<RecordedRequest["response"]>; model?: string }) {
  const tr = useT();
  const calls = response.tool_calls ?? [];
  const seconds = response.duration_ms != null ? formatDuration(response.duration_ms) : "";
  return <section className="req-reply" aria-label={tr("web.requests.reply")}>
    <header className="req-reply-head">
      <h3>{tr("web.requests.reply")}</h3>
      <span className="ctx-request-source">{[model, seconds].filter(Boolean).join(" · ")}</span>
      {response.usage ? <RequestUsage usage={response.usage} /> : null}
    </header>
    {response.reasoning ? <>
      <h4>{tr("web.requests.reasoning")}</h4>
      <pre className="req-reply-text">{response.reasoning}</pre>
    </> : null}
    {response.content ? <pre className="req-reply-text">{response.content}</pre> : null}
    {calls.length ? <>
      <h4>{tr("web.requests.tool_calls")}</h4>
      <pre className="req-reply-text">{JSON.stringify(calls, null, 2)}</pre>
    </> : null}
  </section>;
}

/** A turn's logged request ids, which one is shown, and a loader for it. */
function useTurnRequests(sessionId: string, turn: number, requestIds?: readonly string[]) {
  const [ids, setIds] = useState<string[] | null>(null);
  // Null until picked: the last request, the one that produced the reply on screen.
  const [picked, setPicked] = useState<number | null>(null);
  // Results by request id, so a slow earlier load cannot show under a later pick.
  const [results, setResults] = useState<Record<string, RecordedRequest>>({});
  const idsLoad = useMemo(() => (requestIds ? Promise.resolve([...requestIds])
    : api.turnRequests(sessionId, turn).then((result) => result.requests)), [sessionId, turn, requestIds]);
  useEffect(() => {
    let current = true;
    idsLoad.then((list) => { if (current) setIds(list); }).catch(() => { if (current) setIds([]); });
    return () => { current = false; };
  }, [idsLoad]);
  const load = useCallback(async () => {
    const list = await idsLoad;
    const id = list[picked ?? list.length - 1];
    if (!id) throw new Error("no request kept");
    const result = await api.recordedRequest(sessionId, id);
    setResults((previous) => ({ ...previous, [id]: result }));
    return result;
  }, [idsLoad, picked, sessionId]);
  const total = ids?.length ?? 0;
  const index = picked ?? Math.max(0, total - 1);
  const id = ids?.[index];
  return { total, index, setIndex: setPicked, load, shown: id ? results[id] ?? null : null };
}

/** Every model request of one turn, or of one subagent, one at a time, in the full-request layout. */
export function RequestHistoryDialog({ sessionId, turn = 0, requestIds, onClose }: {
  sessionId: string;
  /** Which user turn, counted from 0 in the order the timeline shows them. */
  turn?: number;
  /** These requests instead of a turn's, such as a subagent's. */
  requestIds?: readonly string[];
  onClose: () => void;
}) {
  const tr = useT();
  const { total, index, setIndex, load, shown: reply } = useTurnRequests(sessionId, turn, requestIds);
  const label = (id: string) => {
    const key = `web.context_category.${id}`;
    const translated = tr(key);
    return translated === key ? id.replace(/[_-]+/g, " ") : translated;
  };
  const model = reply?.meta?.model;
  const extra = total > 0 ? <span className="req-nav">
    <button type="button" className="icon-button ctx-request-tool" disabled={index === 0}
      aria-label={tr("web.requests.previous")} title={tr("web.requests.previous")} onClick={() => setIndex(index - 1)}>
      <CaretLeft size={14} aria-hidden="true" />
    </button>
    <span className="req-nav-step">{tr("web.requests.step", { n: index + 1, total })}</span>
    <button type="button" className="icon-button ctx-request-tool" disabled={index >= total - 1}
      aria-label={tr("web.requests.next")} title={tr("web.requests.next")} onClick={() => setIndex(index + 1)}>
      <CaretRight size={14} aria-hidden="true" />
    </button>
    {model && !reply?.response ? <span className="ctx-request-source">{model}</span> : null}
  </span> : null;
  return <ContextRequestDialog load={load} sessionId={sessionId} label={label} onClose={onClose} title={tr("web.requests.title")} extra={extra}
    failedText={tr("web.requests.none")}
    sourceText={tr(reply?.calibrated_used != null ? "web.requests.counted" : "web.context.request_estimated")}
    after={reply?.response ? <Reply response={reply.response} model={model} /> : null} />;
}
