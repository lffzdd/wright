import { ArrowBendDownLeft, ArrowUUpLeft, At, Code, GitDiff, PushPin, X } from "@phosphor-icons/react";
import { useEffect, useEffectEvent, useRef, useState } from "react";
import { useT } from "../../i18n";
import { CodeView } from "../code/CodeView";
import { OpenInEditor } from "../code/OpenInEditor";
import { useCodeWrap } from "../code/codeWrap";
import { languageForPath } from "../code/highlight";
import { isMarkdown, MarkdownFile } from "./MarkdownFile";
import { toolSummary, treeLetter, usageCallId, type AccessedFile } from "./filesModel";

/** Lines past this are cut from the preview to keep the panel responsive. */
const PREVIEW_LINES = 4000;

type Preview = { text?: string; binary?: boolean; error?: string; picture?: string };

function PictureFile({ path, url }: { path: string; url: string }) {
  const tr = useT();
  const [broken, setBroken] = useState(false);
  if (broken) return <p className="hint">{tr("web.files.picture_unreadable")}</p>;
  return <a className="file-picture" href={url} target="_blank" rel="noopener noreferrer" title={tr("web.tool.image_open")}>
    <img src={url} alt={path} onError={() => setBroken(true)} /></a>;
}

/** The file view's own switches, remembered; until the wrap one is used the view follows the setting. */
const WRAP_KEY = "wright.files.wrap";
const SOURCE_KEY = "wright.files.markdown_source";

function useStoredSwitch(key: string) {
  const [value, setValue] = useState<boolean | undefined>(() => {
    try {
      const stored = localStorage.getItem(key);
      return stored === null ? undefined : stored === "1";
    } catch { return undefined; }
  });
  const set = (next: boolean) => {
    setValue(next);
    try { localStorage.setItem(key, next ? "1" : "0"); } catch { /* storage unavailable */ }
  };
  return [value, set] as const;
}

function PreviewBody({ path, preview, focusLine, wrap, asDocument }: {
  path: string; preview: Preview; focusLine?: number; wrap: boolean; asDocument: boolean;
}) {
  const tr = useT();
  if (preview.error) return <p className="form-error" role="alert">{preview.error}</p>;
  if (preview.text === undefined) return <p className="hint" role="status">{tr("web.inspector_loading")}</p>;
  if (preview.picture && (asDocument || preview.binary)) {
    return <PictureFile key={path} path={path} url={preview.picture} />;
  }
  if (preview.binary) return <p className="hint">{tr("web.binary_file")}</p>;
  if (!preview.text) return <p className="empty-small">{tr("web.empty_file")}</p>;
  if (asDocument) return <MarkdownFile text={preview.text} label={path} />;
  const lines = preview.text.replace(/\n$/, "").split("\n");
  const shown = lines.slice(0, PREVIEW_LINES);
  return <>
    <div className="file-view-code"><CodeView variant="panel" wrap={wrap} lang={languageForPath(path)} label={path}
      focusLine={focusLine} lines={shown.map((text, index) => ({ num: index + 1, text }))} /></div>
    {lines.length > PREVIEW_LINES
      && <p className="hint">{tr("web.files.truncated", { shown: PREVIEW_LINES, total: lines.length })}</p>}
  </>;
}

/** One file's content, with its git status and links to its diff and the call that used it. */
export function FilePreview({
  path, canRead, readFile, focusLine, status, usage, showCall, onKeep, onClose, openChanges, onReference,
  takesFocus = true,
}: {
  path: string;
  canRead: boolean;
  readFile: (path: string) => Promise<{ content: string; binary?: boolean; picture?: string }>;
  focusLine?: number;
  /** Its working-tree git status, if it changed. */
  status?: string;
  /** How this session used it, if it did. */
  usage?: AccessedFile;
  showCall?: (callId: string) => void;
  /** Gives the file a tab of its own. */
  onKeep?: () => void;
  /** Closes the file; the tree beside it stays. A file with its own tab is closed there. */
  onClose?: () => void;
  /** Whether opening it moves the focus into it. */
  takesFocus?: boolean;
  openChanges: (path: string) => void;
  onReference?: (path: string) => void;
}) {
  const tr = useT();
  const [preview, setPreview] = useState<Preview & { path: string }>({ path });
  const ref = useRef<HTMLElement>(null);
  const setting = useCodeWrap();
  const [ownWrap, setWrap] = useStoredSwitch(WRAP_KEY);
  const wrap = ownWrap ?? setting;
  const [source = false, setSource] = useStoredSwitch(SOURCE_KEY);
  // Both are written as text and meant to be looked at.
  const drawn = isMarkdown(path) || /\.svg$/i.test(path);
  // A line to go to only exists in the source.
  const asDocument = drawn && !source && focusLine === undefined;
  useEffect(() => {
    let current = true;
    setPreview({ path });
    if (canRead) {
      readFile(path)
        .then((file) => {
          if (!current) return;
          setPreview({ path, text: file.binary ? "" : file.content, binary: !!file.binary, picture: file.picture });
        })
        .catch((error) => {
          if (current) setPreview({ path, error: error instanceof Error ? error.message : String(error) });
        });
    }
    return () => { current = false; };
  }, [path, canRead, readFile]);
  const opened = useEffectEvent(() => { if (takesFocus) ref.current?.focus(); });
  useEffect(() => { opened(); }, [path]);

  const letter = status ? treeLetter(status) : "";
  const usageCall = usage && showCall ? usageCallId(usage) : undefined;
  return <section ref={ref} tabIndex={-1} className="inspector-file-preview files-preview file-view"
    aria-label={tr("web.content_preview")}>
    <div className="pane-head files-preview-head">
      <span className="crumb-path grow" title={path}>{path}</span>
      {letter && <span className={`badge ${letter}`} title={status}>{letter}</span>}
      {usage && usageCall && <button type="button" className="icon-button sm" onClick={() => showCall?.(usageCall)}
        aria-label={tr("web.files.show_call")} data-tip={`${tr("web.files.show_call")} · ${toolSummary(usage)}`}
        data-tip-pos="bottom">
        <ArrowUUpLeft size={14} /></button>}
      {status && <button type="button" className="icon-button sm" onClick={() => openChanges(path)}
        aria-label={tr("web.files.view_diff")} data-tip={tr("web.files.view_diff")} data-tip-pos="bottom">
        <GitDiff size={14} /></button>}
      {canRead && <OpenInEditor path={path} line={focusLine} />}
      {onReference && <button type="button" className="icon-button" onClick={() => onReference(path)}
        aria-label={tr("web.cite")} title={tr("web.cite")} data-tip={tr("web.cite")} data-tip-pos="bottom">
        <At size={14} aria-hidden="true" /></button>}
      {drawn && focusLine === undefined && <button type="button" className={`icon-button sm${source ? " on" : ""}`}
        onClick={() => setSource(!source)} aria-pressed={source} aria-label={tr("web.files.source")}
        data-tip={tr("web.files.source")} data-tip-pos="bottom"><Code size={14} aria-hidden="true" /></button>}
      {!asDocument && !preview.binary && <button type="button" className={`icon-button sm${wrap ? " on" : ""}`}
        onClick={() => setWrap(!wrap)} aria-pressed={wrap} aria-label={tr("web.code.wrap")}
        data-tip={tr("web.code.wrap")} data-tip-pos="bottom">
        <ArrowBendDownLeft size={14} aria-hidden="true" /></button>}
      {onKeep && <button type="button" className="icon-button sm" onClick={onKeep} aria-label={tr("web.files.keep_tab")}
        data-tip={tr("web.files.keep_tab_hint")} data-tip-pos="bottom"><PushPin size={14} aria-hidden="true" /></button>}
      {onClose && <button type="button" className="icon-button sm" onClick={onClose}
        aria-label={tr("web.files.close_file")} data-tip={tr("web.files.close_file")} data-tip-pos="bottom">
        <X size={14} aria-hidden="true" /></button>}
    </div>
    <PreviewBody path={path} preview={preview.path === path ? preview : {}} focusLine={focusLine} wrap={wrap}
      asDocument={asDocument} />
  </section>;
}
