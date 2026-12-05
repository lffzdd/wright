import { useT } from "../../i18n";
import {
  DIFF_PREVIEW_ROWS, DiffBody, DirectoryTree, NumberedContent, PlainOutput, ReadToolbar, SandboxDenialHint,
  SearchResults, TestFailureOutput, WebResults, isNumbered, searchMatches, webHits, type SandboxDenial,
} from "./ToolBodies";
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
  sessionId?: string;
};

const exitFailed = (view: ToolView) => view.code !== null && view.code !== 0;

function DenialHint({ view }: { view: ToolView }) {
  const denial = view.metricSource?.sandbox_denial;
  if (!denial) return null;
  return <SandboxDenialHint denial={denial as SandboxDenial} sessionId={view.sessionId} />;
}

/** Plain text output: a failing test run, numbered file lines, or raw text. */
function TextOutput({ view, structured }: { view: ToolView; structured: boolean }) {
  const { body, path } = view;
  if (view.testFailed) return <TestFailureOutput text={body} />;
  if (structured && isNumbered(body)) return <NumberedContent text={body} path={path} />;
  return <PlainOutput body={body} failed={exitFailed(view)} structured={structured} live={view.phase === "running"} />;
}

/** The richest view the result supports: a tree, matches, links, file lines, a diff or text. */
function ResultView({ view }: { view: ToolView }) {
  const { directory, matches, hits, content, body, path, phase } = view;
  if (directory) {
    return <DirectoryTree source={directory} globStyle={view.refKind === "glob" && !isDirectoryTool(view.name)} />;
  }
  if (matches && phase === "succeeded") {
    const literal = view.metricSource?.fixed_string === true || view.args?.fixed_string === true;
    return <SearchResults matches={matches} pattern={view.pattern} literal={literal} />;
  }
  if (hits && phase === "succeeded") return <WebResults hits={hits} />;
  if (content !== null && isNumbered(content)) return <NumberedContent text={content} path={path} />;
  if (!body) return null;
  if (view.family === "edit") return <DiffBody text={body} limit={DIFF_PREVIEW_ROWS} path={path} />;
  return <TextOutput view={view} structured />;
}

function ShellBody({ view }: { view: ToolView }) {
  const tr = useT();
  const { command, body, code } = view;
  return <div className="term">
    {command && <div className="term-cmd"><span className="term-prompt">$ </span>{command}</div>}
    {view.rejected && body && <p className="plan-rejection">{body}</p>}
    {body && <TextOutput view={view} structured={false} />}
    {code !== null && view.phase !== "running"
      && <div className={`term-exit${code !== 0 ? " failed" : ""}`}>{tr("web.exit_code", { code })}</div>}
    <DenialHint view={view} />
  </div>;
}

/** The expanded part of a tool card. */
export function ToolCardBody({ view }: { view: ToolView }) {
  const tr = useT();
  if (view.family === "shell") return <ShellBody view={view} />;
  const { readRange, path, body } = view;
  return <>
    {readRange && path && <ReadToolbar path={path} line={readRange.start} />}
    {view.rejected && body && <p className="plan-rejection">{body}</p>}
    <ResultView view={view} />
    <DenialHint view={view} />
    {view.hasDiff && !body && <p className="empty-small">{tr("web.no_diff")}</p>}
    {view.hasDiff && view.diffTruncated && <p className="hint" role="status">{tr("web.diff_truncated")}</p>}
  </>;
}
