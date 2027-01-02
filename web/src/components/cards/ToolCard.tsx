import { CaretRight } from "@phosphor-icons/react";
import { memo, useContext, useEffect, useRef, useState, type ReactNode } from "react";
import { useT } from "../../i18n";
import type { ArtifactRef, TimelineItem, ToolState } from "../../types";
import { RevealCallContext } from "../timeline/revealCall";
import { ApprovalTag, approvalOf, refusalOf, RefusedCall } from "./PermissionRecord";
import { browserSubject, isBrowserTool } from "./BrowserOutput";
import { PlanToolCard, planCardPayload, planRejection } from "./PlanCard";
import { findingsOf } from "../review/findings";
import { ReviewCard } from "../review/ReviewCard";
import { suggestedBlocks } from "../timeline/offer";
import { BlockOffer } from "./BlockOffer";
import { InstructionOffer, proposedChange } from "./InstructionOffer";
import { PresetOffer, proposedPreset } from "./PresetOffer";
import { StatusGlyph, cardStatus } from "./toolHead";
import { QuestionRecord } from "./QuestionRecord";
import { compactToolBody, directoryEntryCount, looksLikeTestFailure, matchCount, searchMatches, webHits } from "./ToolBodies";
import { FoldedCardsContext } from "./foldedCards";
import { ToolCardBody, type ToolView } from "./ToolCardBody";
import {
  exitCode, isDirectoryTool, localizedToolLabel, referenceToolCompact, referenceToolKind, toolCategory, toolFamily,
  toolIcon, withoutExitLine,
} from "./toolKinds";
import { arg, asRecord, commandNote, failureText, resultSubject, textOf, webSubject } from "./values";
import { formatDuration } from "../../numbers";

/** Prefer ToolResult.display.diff, then data.diff for older sessions. */
function editDiffSource(
  family: string,
  data: Record<string, unknown> | null | undefined,
  display: unknown,
): Record<string, unknown> | null | undefined {
  if (family !== "edit") return data;
  const shown = asRecord(display);
  if (typeof shown?.diff === "string") return shown;
  if (typeof data?.diff === "string") return data;
  return shown ?? data;
}

/**
 * Expand while the call is in flight and fold once it finishes, except that edits stay open
 * stay open for the rest of their live turn, and pictures and a failed command's output stay in view.
 */
function defaultToolExpanded(phase: string | undefined, family: string, live: boolean, inView: boolean) {
  return phase === "running" || (live && family === "edit") || inView;
}

function rawOutput(output: string | undefined, result: Record<string, unknown> | null | undefined) {
  if (output) return output;
  if (!result) return "";
  return typeof result.output === "string" ? result.output : JSON.stringify(result, null, 2);
}

/** Lines added and removed: the counts the tool reported, else the diff's +/- lines. */
function editCounts(source: Record<string, unknown> | null | undefined, lines: string[]) {
  const count = (key: string, sign: string) => {
    const value = source?.[key];
    return typeof value === "number" ? value : lines.filter((line) => line.startsWith(sign)).length;
  };
  return { added: count("additions", "+"), deleted: count("deletions", "-") };
}

/** Entries a listing returned; a plain-text listing counts its lines. */
function listedCount(result: Record<string, unknown> | null | undefined, data: unknown, lineCount: number) {
  const entries = directoryEntryCount(result, data);
  if (entries) return entries;
  return typeof result?.output === "string" && !result.output.trim().startsWith("{") ? lineCount : 0;
}

function lineRange(source: Record<string, unknown> | null | undefined) {
  const start = source?.start_line;
  const end = source?.end_line;
  if (typeof start !== "number" || typeof end !== "number" || end < start) return null;
  return { start, end };
}

/** How large the picture is that `read` looked at. */
function pictureSize(source: Record<string, unknown> | null | undefined): string {
  if (source?.type !== "image" || !source.width || !source.height) return "";
  return `${source.width}×${source.height}`;
}

/** The call's argument in the header: the command, or the pattern and path it worked on. */
function ToolArg({ family, command, note, pattern, path }: {
  family: string; command: string; note: string; pattern: string; path: string;
}) {
  if (family === "shell") {
    return command ? <span className="tool-arg mono" title={command}>
      {note && <span className="tool-arg-note">{note}</span>}
      {note ? <span className="tool-arg-dim">{command}</span> : command}
    </span> : null;
  }
  if (!pattern && !path) return null;
  if (!pattern && path.includes("/") && !/^https?:\/\//i.test(path)) {
    return <span className="tool-arg tool-arg-path mono" title={path}><bdi>{path}</bdi></span>;
  }
  return <span className="tool-arg mono" title={[pattern, path].filter(Boolean).join(" ")}>
    {pattern}{pattern && path ? <span className="tool-arg-dim"> {path}</span> : path}
  </span>;
}

export const ToolCard = memo(function ToolCard({
  name, phase, args, result, data, display, duration, output, kind, sessionId, enter, callId, live = false, audit,
  approval: stamped, artifacts,
}: {
  /** Files the tool returned; the card shows the pictures among them. */
  artifacts?: ArtifactRef[];
  /** How the permission check decided this call. */
  audit?: ToolState["permission_audit"];
  approval?: ToolState["approval"];
  enter?: boolean;
  /** Anchors the card so other views can scroll to this call. */
  callId?: string;
  /** The card's turn is still running. */
  live?: boolean;
  sessionId?: string;
  name: string;
  phase?: string;
  args?: Record<string, unknown>;
  result?: Record<string, unknown> | null;
  data?: unknown;
  /** ToolResult.display: what the interface shows when it differs from the model's data. */
  display?: unknown;
  duration?: number | null;
  output?: string;
  kind?: string;
}) {
  const tr = useT();
  const family = toolFamily(name, kind);
  const reveal = useContext(RevealCallContext);
  const folded = useContext(FoldedCardsContext);
  const [toggled, setToggled] = useState<boolean | null>(null);
  const phaseRef = useRef(phase);
  useEffect(() => {
    if (phaseRef.current === "running" && phase !== "running") setToggled(null);
    phaseRef.current = phase;
  }, [phase]);
  // `request` changes on every ask, so asking again re-opens a card the person folded.
  // A reveal aimed at a subagent opens its card, not the spawn_agent call above it.
  const revealId = reveal?.agentTaskId ? undefined : reveal?.callId;
  const revealRequest = reveal?.request;
  useEffect(() => {
    if (revealId && callId && revealId === callId) setToggled(true);
  }, [revealId, revealRequest, callId]);
  const images = (artifacts ?? []).filter((artifact) => artifact.media_type.startsWith("image/"));
  const command = arg(args, ["command", "cmd"]);
  const path = arg(args, ["path", "file", "file_path", "target", "directory"])
    || resultSubject(name, data ?? result, display)
    || (isBrowserTool(name) ? browserSubject(name, args) : webSubject(args));
  const pattern = family === "shell" || family === "edit" ? "" : arg(args, ["pattern", "query", "regex", "symbol"]);
  const code = family === "shell" ? exitCode(result, data) : null;
  const metricSource = data && typeof data === "object" ? data as Record<string, unknown> : result;
  const refusal = refusalOf(phase, metricSource);
  const approval = approvalOf(audit, stamped, Boolean(refusal));
  const planPayload = planCardPayload({ name, phase, display, data: metricSource, args, err: textOf(result?.err) });
  if (planPayload) return <PlanToolCard {...planPayload} enter={enter} callId={callId} />;
  const diffSource = editDiffSource(family, metricSource, display);
  const hasDiff = family === "edit" && typeof diffSource?.diff === "string";
  const fallback = result ?? (data && typeof data === "object" ? data as Record<string, unknown> : null);
  const text = hasDiff ? diffSource.diff as string : compactToolBody(name, rawOutput(output, result), fallback);
  const body = code === null ? text : withoutExitLine(text, code);
  const category = toolCategory(name, kind);
  const isDirectory = category === "directories";
  const isSearch = category === "searches";
  const matches = isSearch ? searchMatches(metricSource) : null;
  const hits = category === "web" ? webHits(metricSource) : null;
  const directory = isDirectory && Array.isArray(metricSource?.entries) ? metricSource : null;
  const showsContent = !isDirectory && !isSearch && family !== "shell" && family !== "edit";
  const content = showsContent && typeof metricSource?.content === "string" ? metricSource.content : null;
  // A plan rule turning an update down is not a tool failure: the plan is unchanged and the model retries.
  const rejection = phase === "failed" && category === "plans" ? planRejection(display) : null;
  // A delegation someone stopped is not a failed call; its subagent card says why.
  const stopped = name === "spawn_agent" && phase === "failed" && metricSource?.status === "cancelled";
  // Neither is a call that was refused, or withdrawn while it waited for an answer: it never ran.
  const unrun = Boolean(refusal) || (phase === "failed" && (approval === "deny" || approval === "abort"));
  const failed = !rejection && !stopped && !unrun && (phase === "failed" || (code !== null && code !== 0));
  const refKind = referenceToolKind(name, kind);
  const failedCommand = family === "shell" && phase !== "running" && failed;
  const inView = failedCommand || images.length > 0;
  const open = toggled ?? (!folded && !rejection && defaultToolExpanded(phase, family, live, inView));
  const Icon = toolIcon(name, category, refKind);
  const bodyLines = body.split("\n").filter(Boolean);
  const testFailed = family === "shell" && code !== null && code !== 0 && looksLikeTestFailure(body);
  const readRange = category === "reads" && phase !== "failed" && metricSource?.unchanged !== true
    ? lineRange(metricSource) : null;
  const compact = referenceToolCompact(refKind) || (refKind === "tool" && ["web", "browser", "directories"].includes(category));
  let status = stopped ? "cancelled" : cardStatus(phase, failed);
  if (unrun) status = approval === "abort" ? "cancelled" : "denied";
  const metaParts: ReactNode[] = [];
  if (family === "edit") {
    const { added, deleted } = editCounts(diffSource, bodyLines);
    if (phase !== "failed" && (phase === "succeeded" || added + deleted > 0)) {
      metaParts.push(<><span className="edit-add">+{added}</span> <span className="edit-del">−{deleted}</span></>);
    }
  }
  const directoryCount = family === "read" && isDirectoryTool(name) ? listedCount(result, data, bodyLines.length) : 0;
  if (phase === "succeeded") {
    if (directoryCount > 0) metaParts.push(tr(directoryCount === 1 ? "web.n_files_one" : "web.n_files", { count: directoryCount }));
    if (matches) {
      const files = new Set(matches.map((match) => String(match.path ?? ""))).size;
      metaParts.push(tr("web.steps.match_count", { count: matchCount(matches), files }));
    }
    if (hits) metaParts.push(tr("web.steps.result_count", { count: hits.length }));
  }
  const pixels = phase === "succeeded" ? pictureSize(metricSource) : "";
  if (pixels) metaParts.push(pixels);
  if (readRange) metaParts.push(tr("web.n_lines", { count: readRange.end - readRange.start + 1 }));
  if (code !== null && code !== 0) {
    metaParts.push(<span className="edit-del">{tr("web.exit_code", { code })}</span>);
  }
  const background = name === "shell" && Boolean(backgroundId(metricSource));
  // Its time is how long starting it took, which reads as if it had ended.
  if (typeof duration === "number" && !background) metaParts.push(formatDuration(duration));
  const view: ToolView = {
    name, family, refKind, phase, path, pattern, command, body, code, testFailed, rejected: Boolean(rejection), args,
    metricSource, directory, matches, hits, content, readRange, hasDiff,
    diffTruncated: diffSource?.diff_truncated === true, display, sessionId, images,
  };
  return <div className={`tl-indent${enter ? " enter" : ""}`} data-call-id={callId || undefined}>
    <section className={`tool tool-card${compact ? " compact" : ""}${open ? " open" : ""}`}
      data-status={status} data-kind={refKind}>
      <button type="button" className="tool-card-head tool-head" aria-expanded={open}
        onClick={() => setToggled(!(toggled ?? open))}>
        <span className="tool-ic" aria-hidden="true"><Icon size={14} /></span>
        <span className="tool-name">{localizedToolLabel(name, tr)}</span>
        <ToolArg family={family} command={command} note={commandNote(args)} pattern={pattern} path={path} />
        <span className="tool-meta">
          {rejection && <span className="denied-pill">{tr("web.plan.not_applied")}</span>}
          <ApprovalTag approval={approval} audit={audit} />
          {stopped && <span className="denied-pill">{tr("web.subagent.status.cancelled")}</span>}
          {background && <span className="denied-pill">{tr("web.command.background")}</span>}
          {phase === "failed" && code === null && !rejection && !stopped && !unrun
            && <span className="fail-pill">{tr("web.status.failed")}</span>}
          {metaParts.map((part, index) => <span key={index} className="tool-meta-part">{part}</span>)}
        </span>
        <span className="tool-st" aria-hidden="true"><StatusGlyph status={status} /></span>
        <CaretRight size={14} className="tool-chev" aria-hidden="true" />
      </button>
      {open && <div className={`tool-card-body tool-body${failed ? " failed" : ""}`}>
        {refusal ? <RefusedCall refusal={refusal} byPerson={approval === "deny"} args={args} />
          : <ToolCardBody view={view} />}
      </div>}
    </section>
  </div>;
});

function dataText(data: unknown) {
  if (typeof data === "string") return data;
  return data == null ? "" : JSON.stringify(data, null, 2);
}

function toolOutput(tool: ToolState): string {
  const data = tool.data;
  const record = data && typeof data === "object" ? data as Record<string, unknown> : null;
  const streams = record ? [record.stdout, record.stderr].filter((value) => typeof value === "string" && value) : [];
  const structuredOutput = record ? streams.join("\n") || textOf(record.output) : "";
  const error = tool.err && failureText(tool.display, tool.err);
  // Without command output the error already says what happened; its envelope is diagnostics.
  if (error && !structuredOutput) return error;
  const body = structuredOutput || tool.output || dataText(data);
  return [error, body].filter(Boolean).join("\n");
}

function timelineTool(item: TimelineItem): ToolState {
  const result = item.result;
  const envelope = result && ("ok" in result || "data" in result || "err" in result);
  return {
    call_id: item.call_id || item.id, name: item.name || item.kind,
    arguments: item.arguments, output: item.output,
    data: envelope ? result.data : result,
    display: envelope ? result.display : undefined,
    err: envelope ? textOf(result.err) : undefined,
    artifacts: envelope && Array.isArray(result.artifacts) ? result.artifacts as ArtifactRef[] : undefined,
    permission_audit: envelope ? result.permission_audit as ToolState["permission_audit"] : undefined,
    approval: item.approval,
  };
}

/** What the terminal's Agent tab and the overview show for one shell call in the transcript. */
export type ShellCall = {
  callId: string; command: string; phase: string; code: number | null; output: string; durationMs: number | null;
  refused: boolean;
  /** What the agent said it does, for a long one. */
  note?: string;
  /** Set when the call left the command running. */
  backgroundId: string | null;
  /** The command it left running is over. */
  ended?: boolean;
};

export const isShellItem = (item: TimelineItem) => item.kind === "shell" || item.name === "shell";

/** The id of a command the call left running, or null when the command ended with the call. */
function backgroundId(data: Record<string, unknown> | null | undefined): string | null {
  const id = data?.command_id;
  if (typeof id !== "string" || data?.terminal === true) return null;
  // `server &` ends with a code of its own while the server runs on.
  return data?.left_running === true || exitCode(data, null) === null ? id : null;
}

export function shellCallFromTimeline(item: TimelineItem): ShellCall {
  const tool = timelineTool(item);
  const data = tool.data && typeof tool.data === "object" ? tool.data as Record<string, unknown> : null;
  const command = item.arguments?.command ?? item.arguments?.cmd;
  return {
    callId: tool.call_id, command: typeof command === "string" ? command : "", note: commandNote(item.arguments), phase: item.phase ?? "",
    code: exitCode(data, null), output: toolOutput(tool), durationMs: item.duration_ms ?? null,
    refused: Boolean(refusalOf(item.phase, tool.data)), backgroundId: backgroundId(data),
  };
}

export function toolCardFromTimeline(item: TimelineItem, sessionId?: string, enter?: boolean, live?: boolean) {
  const tool = timelineTool(item);
  if (tool.name === "ask_user") {
    return <QuestionRecord key={item.id} args={tool.arguments} data={tool.data} phase={item.phase} enter={enter} />;
  }
  const offered = item.phase === "failed" ? null : suggestedBlocks(tool.name, tool.arguments);
  if (offered) {
    return <BlockOffer key={item.id} ids={offered} data={tool.data} callId={tool.call_id} sessionId={sessionId}
      enter={enter} />;
  }
  const change = item.phase === "failed" ? null : proposedChange(tool.name, tool.data);
  if (change) return <InstructionOffer key={item.id} change={change} callId={tool.call_id} enter={enter} />;
  const wish = item.phase === "failed" ? null : proposedPreset(tool.name, tool.data);
  if (wish !== null) return <PresetOffer key={item.id} wish={wish} callId={tool.call_id} enter={enter} />;
  const data = tool.data && typeof tool.data === "object" ? tool.data as Record<string, unknown> : null;
  const findings = item.phase === "failed" ? null : findingsOf(tool.display);
  if (findings) {
    return <ReviewCard key={item.id} callId={tool.call_id} findings={findings} sessionId={sessionId} enter={enter} />;
  }
  const planPayload = planCardPayload({
    name: tool.name, phase: item.phase, display: tool.display, data: tool.data, args: tool.arguments, err: tool.err,
  });
  if (planPayload) return <PlanToolCard key={item.id} callId={tool.call_id} {...planPayload} enter={enter} />;
  return <ToolCard key={item.id} callId={tool.call_id} name={tool.name} phase={item.phase} args={tool.arguments}
    result={data} display={tool.display} duration={item.duration_ms} output={toolOutput(tool)} kind={item.kind}
    sessionId={sessionId} enter={enter} live={live} audit={tool.permission_audit} approval={tool.approval}
    artifacts={tool.artifacts} />;
}

export function toolCardFromState(tool: ToolState, sessionId?: string, enter?: boolean, live?: boolean) {
  if (tool.name === "ask_user") {
    const { call_id: key, arguments: args, data, phase } = tool;
    return <QuestionRecord key={key} args={args} data={data} phase={phase} enter={enter} />;
  }
  const offered = tool.phase === "failed" ? null : suggestedBlocks(tool.name, tool.arguments);
  if (offered) {
    return <BlockOffer key={tool.call_id} ids={offered} data={tool.data} callId={tool.call_id} sessionId={sessionId}
      enter={enter} />;
  }
  const change = tool.phase === "failed" ? null : proposedChange(tool.name, tool.data);
  if (change) return <InstructionOffer key={tool.call_id} change={change} callId={tool.call_id} enter={enter} />;
  const wish = tool.phase === "failed" ? null : proposedPreset(tool.name, tool.data);
  if (wish !== null) return <PresetOffer key={tool.call_id} wish={wish} callId={tool.call_id} enter={enter} />;
  const findings = tool.phase === "failed" ? null : findingsOf(tool.display);
  if (findings) {
    return <ReviewCard key={tool.call_id} callId={tool.call_id} findings={findings} sessionId={sessionId}
      enter={enter} />;
  }
  const planPayload = planCardPayload({
    name: tool.name, phase: tool.phase, display: tool.display, data: tool.data, args: tool.arguments, err: tool.err,
  });
  if (planPayload) return <PlanToolCard key={tool.call_id} callId={tool.call_id} {...planPayload} enter={enter} />;
  return <ToolCard key={tool.call_id} callId={tool.call_id} name={tool.name} phase={tool.phase} args={tool.arguments}
    data={tool.data} display={tool.display} output={toolOutput(tool)} sessionId={sessionId} enter={enter}
    live={live} audit={tool.permission_audit} approval={tool.approval} artifacts={tool.artifacts} />;
}
