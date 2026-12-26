import { WarningCircle } from "@phosphor-icons/react";
import { useT } from "../../i18n";
import {
  DIFF_PREVIEW_ROWS, DiffBody, DirectoryTree, NumberedContent, PlainOutput, ReadToolbar, SandboxDenialHint,
  SearchResults, TestFailureOutput, WebResults, isNumbered, searchMatches, webHits, type SandboxDenial,
} from "./ToolBodies";
import { BrowserOutput, isBrowserTool, ServedPorts, ToolImages } from "./BrowserOutput";
import type { ArtifactRef } from "../../types";
import { AGENT_TOOLS, AgentOutput, agentRecord } from "./AgentOutput";
import { Expandable, parseJsonOutput } from "./StructuredOutput";
import { isDirectoryTool } from "./toolKinds";

/** What a tool card's body draws from, worked out once by the card. */
export type ToolView = {
  name: string;
  family: string;
  refKind: string;
  phase?: string;
  path: string;
  pattern: string;
  command: string;
  body: string;
  code: number | null;
  testFailed: boolean;
  rejected: boolean;
  args?: Record<string, unknown>;
  metricSource?: Record<string, unknown> | null;
  directory: Record<string, unknown> | null;
  matches: ReturnType<typeof searchMatches>;
  hits: ReturnType<typeof webHits>;
  content: string | null;
  readRange: { start: number; end: number } | null;
  hasDiff: boolean;
  diffTruncated: boolean;
  display?: unknown;
  sessionId?: string;
  images: ArtifactRef[];
};

/** Files `read` shows as text it drew out of them. */
const EXTRACTED = new Set(["notebook", "pdf"]);

const exitFailed = (view: ToolView) => view.code !== null && view.code !== 0;

function DenialHint({ view }: { view: ToolView }) {
  const denial = view.metricSource?.sandbox_denial;
  if (!denial) return null;
  return <SandboxDenialHint denial={denial as SandboxDenial} sessionId={view.sessionId} />;
}

/** `InputValidationError: …` → its type and the message; anything else is all message. */
function splitError(line: string): { type: string; message: string } {
  const named = /^([A-Z][A-Za-z]*(?:Error|Exception)):\s*(.*)$/.exec(line);
  return named ? { type: named[1], message: named[2] } : { type: "", message: line };
}

/**
 * Why a tool call failed or was turned down: the first line as a sentence, with its error type
 * on its own when it has one, and any further lines underneath as they came.
 */
export function ToolError({ text, tone }: { text: string; tone: "danger" | "warning" }) {
  const [first, ...rest] = text.trim().split("\n");
  const { type, message } = splitError(first);
  const detail = rest.join("\n").trim();
  return <div className={`tool-error ${tone}`} role="status">
    <WarningCircle size={14} weight="fill" aria-hidden="true" />
    <div className="tool-error-text">
      {type && <span className="tool-error-type">{type}</span>}
      <p>{message || type}</p>
      {detail && <pre>{detail}</pre>}
    </div>
  </div>;
}

/** Plain text output: a failing test run, numbered file lines, or raw text. */
function TextOutput({ view, structured }: { view: ToolView; structured: boolean }) {
  const { body, path } = view;
  if (view.testFailed) return <TestFailureOutput text={body} />;
  if (structured && isNumbered(body)) return <NumberedContent text={body} path={path} />;
  return <PlainOutput body={body} failed={exitFailed(view)} structured={structured} live={view.phase === "running"} />;
}

/** What a language server found broken after the edit and not before it. */
function CausedErrors({ data }: { data?: Record<string, unknown> | null }) {
  const tr = useT();
  const errors = Array.isArray(data?.new_errors) ? data.new_errors.map(String) : [];
  if (!errors.length) return null;
  const more = typeof data?.more_new_errors === "number" ? data.more_new_errors : 0;
  const lines = [tr("web.edit.new_errors", { count: errors.length + more }), ...errors];
  if (more) lines.push(tr("web.edit.more_errors", { count: more }));
  return <ToolError tone="warning" text={lines.join("\n")} />;
}

/** The richest view the result supports: a tree, matches, links, file lines, a diff or text. */
function ResultView({ view }: { view: ToolView }) {
  const { directory, matches, hits, content, body, path, phase } = view;
  if (directory) {
    return <DirectoryTree source={directory} globStyle={view.refKind === "glob" && !isDirectoryTool(view.name)} />;
  }
  if (matches && phase === "succeeded") {
    const literal = view.metricSource?.fixed_string === true || view.args?.fixed_string === true;
    const source = view.metricSource;
    const limited = source?.truncated === true ? "limited" : undefined;
    const partial = source?.incomplete === true ? "unfinished" : limited;
    return <SearchResults matches={matches} pattern={view.pattern} literal={literal} partial={partial} />;
  }
  if (hits && phase === "succeeded") return <WebResults hits={hits} />;
  if (content !== null && isNumbered(content)) return <NumberedContent text={content} path={path} />;
  // Cells and pages come as marked-up text, whose lines and tags must stay as they are.
  if (content && EXTRACTED.has(String(view.metricSource?.type))) {
    return <Expandable><pre className="term-body">{content}</pre></Expandable>;
  }
  if (!body) return null;
  if (isBrowserTool(view.name) && view.metricSource) return <BrowserOutput data={view.metricSource} />;
  // The picture is right above, and the header has its size.
  if (view.metricSource?.type === "image" && view.images.length > 0) return null;
  const agent = AGENT_TOOLS.has(view.name) ? agentRecord(parseJsonOutput(body)) : null;
  if (agent) return <AgentOutput name={view.name} record={agent} display={view.display} />;
  if (view.family === "edit") {
    return <><DiffBody text={body} limit={DIFF_PREVIEW_ROWS} path={path} /><CausedErrors data={view.metricSource} /></>;
  }
  return <TextOutput view={view} structured />;
}

function ShellBody({ view }: { view: ToolView }) {
  const { command, body } = view;
  return <div className="term">
    {command && <div className="term-cmd">
      <Expandable><span className="term-prompt">$ </span>{command}</Expandable>
    </div>}
    {view.rejected && body && <p className="plan-rejection">{body}</p>}
    {body && <TextOutput view={view} structured={false} />}
    <ServedPorts data={view.metricSource} />
    <DenialHint view={view} />
  </div>;
}

/** The expanded part of a tool card. */
export function ToolCardBody({ view }: { view: ToolView }) {
  const tr = useT();
  if (view.family === "shell") return <ShellBody view={view} />;
  const { readRange, path, body } = view;
  // A turned-down plan update or a call that failed before running has only its error to show.
  if (body && (view.rejected || (view.phase === "failed" && view.code === null))) {
    return <><ToolError text={body} tone={view.rejected ? "warning" : "danger"} /><DenialHint view={view} /></>;
  }
  return <>
    {readRange && path && <ReadToolbar path={path} line={readRange.start} />}
    {view.images.length > 0 && view.sessionId && <ToolImages images={view.images} sessionId={view.sessionId} />}
    <ResultView view={view} />
    <DenialHint view={view} />
    {view.hasDiff && !body && <p className="empty-small">{tr("web.no_diff")}</p>}
    {view.hasDiff && view.diffTruncated && <p className="hint" role="status">{tr("web.diff_truncated")}</p>}
  </>;
}
