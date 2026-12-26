import { ArrowUUpLeft, TreeStructure } from "@phosphor-icons/react";
import { Fragment, useState } from "react";
import { useT } from "../../i18n";
import { FileIcon, FolderIcon } from "./fileIcons";
import { absolutePath, accessKind, splitPath, toolRuns, toolSummary, usageCallId, type AccessedFile } from "./filesModel";

const isRootPath = (path: string) => /^\.?\/?$/.test(path);

/** The calls a tool's button steps through, newest first; the latest one when only that is known. */
const callsOf = (file: AccessedFile, tool: string) => {
  const all = file.calls?.[tool];
  if (all?.length) return [...all].reverse();
  const latest = file.last_calls?.[tool];
  return latest ? [latest] : [];
};

/** Each tool jumps to its latest call; clicking it again steps back to the one before, then wraps. */
function ToolCalls({ file, showCall }: { file: AccessedFile; showCall: (callId: string) => void }) {
  const tr = useT();
  const perTool = Object.entries(file.tools ?? {});
  // How far back each tool's button has stepped; the next click shows this call.
  const [steps, setSteps] = useState<Record<string, number>>({});
  const jump = (tool: string, ids: string[]) => {
    const at = (steps[tool] ?? 0) % ids.length;
    showCall(ids[at]);
    setSteps({ ...steps, [tool]: at + 1 });
  };
  return <span className="files-calls" role="group" aria-label={`${tr("web.files.show_call")}: ${file.path}`}>
    <ArrowUUpLeft size={12} aria-hidden="true" />
    {perTool.map(([tool, runs], index) => {
      const ids = callsOf(file, tool);
      const title = ids.length > 1 ? tr("web.files.step_tool_calls", { tool, count: ids.length })
        : tr("web.files.show_tool_call", { tool });
      return <Fragment key={tool}>
        {index > 0 && <span className="files-calls-sep" aria-hidden="true">·</span>}
        {ids.length
          ? <button type="button" className="files-show-call" onClick={() => jump(tool, ids)}
            title={title}>{toolRuns(tool, runs)}</button>
          : <span className="files-calls-plain">{toolRuns(tool, runs)}</span>}
      </Fragment>;
    })}
  </span>;
}

/** What the session did to a file, linked to the calls when the conversation can show them. */
function UsageCell({ file, count, showCall }: {
  file: AccessedFile; count: number; showCall?: (callId: string) => void;
}) {
  const tr = useT();
  if (showCall && Object.keys(file.tools ?? {}).length) return <ToolCalls file={file} showCall={showCall} />;
  const callId = showCall ? usageCallId(file) : undefined;
  if (!showCall || !callId) {
    return <span className="muted" title={tr("web.files.access_count", { count })}>{toolSummary(file)}</span>;
  }
  return <button type="button" className="files-show-call" onClick={() => showCall(callId)}
    aria-label={`${tr("web.files.show_call")}: ${file.path}`} title={tr("web.files.show_call")}>
    <ArrowUUpLeft size={12} aria-hidden="true" /><span>{toolSummary(file)}</span>
  </button>;
}

function UsageIcon({ written, isDir, name }: { written: boolean; isDir: boolean; name: string }) {
  const tr = useT();
  if (written) return <span className="badge M" title={tr("web.files.filter_changed")}>M</span>;
  return isDir ? <FolderIcon /> : <FileIcon name={name} />;
}

/** The files this session worked on, latest first. */
export function SessionFileList({
  files, dirPaths, accessCounts, canRead, projectName, projectRoot, showCall, openFile, reveal,
}: {
  files: AccessedFile[];
  /** Folders known from loaded listings, so a grep over `src` reads as a folder. */
  dirPaths: Set<string>;
  accessCounts: Record<string, number>;
  canRead: boolean;
  projectName: string;
  projectRoot?: string;
  showCall?: (callId: string) => void;
  openFile: (path: string) => void;
  reveal: (path: string, isDir: boolean) => void;
}) {
  const tr = useT();
  return <section className="files-session" aria-label={tr("web.files.session")}>
    <div className="list-rows">
      {files.map((file) => {
        const isRoot = isRootPath(file.path);
        const isDir = isRoot || dirPaths.has(file.path);
        const target = isRoot ? "" : file.path;
        const { dir, name } = splitPath(file.path);
        return <div className="lr" key={file.path}>
          <UsageIcon written={accessKind(file).kind === "modified"} isDir={isDir} name={name} />
          {/* A folder opens in the tree; a file opens its preview. */}
          <button type="button" className="grow mono files-session-path" disabled={!canRead}
            data-path={isDir ? undefined : file.path}
            onClick={() => isDir ? reveal(target, true) : openFile(file.path)}
            title={absolutePath(file.path, projectRoot)}>
            <bdi>{isRoot
              ? <b>{projectName || file.path}</b>
              : <><span>{dir}</span><b>{name}{isDir ? "/" : ""}</b></>}</bdi>
          </button>
          <UsageCell file={file} count={accessCounts[file.path] ?? 1} showCall={showCall} />
          <button type="button" className="icon-button sm" onClick={() => reveal(target, isDir)} disabled={!canRead}
            aria-label={`${tr("web.files.locate")}: ${file.path}`} title={tr("web.files.locate")}>
            <TreeStructure size={14} /></button>
        </div>;
      })}
    </div>
  </section>;
}
