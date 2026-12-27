import { ArrowBendDownLeft, ArrowUUpLeft, At, Code, Copy, GitDiff, Path, PushPin, X } from "@phosphor-icons/react";
import { useEffect, useEffectEvent, useRef, useState } from "react";
import { copyText } from "../../app/browser";
import { useT } from "../../i18n";
import { OpenInEditor } from "../code/OpenInEditor";
import { useCodeWrap } from "../code/codeWrap";
import { DotsIcon } from "../ui/chromeIcons";
import { MenuButton, type MenuEntry } from "../ui/Menu";
import { formatSize } from "../cards/values";
import { FileCode } from "./FileCode";
import { isMarkdown, MarkdownFile } from "./MarkdownFile";
import { toolSummary, treeLetter, usageCallId, type AccessedFile } from "./filesModel";
import { useFileContent, type Preview, type ReadFile } from "./useFileContent";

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

function PreviewBody({ path, preview, focusLine, wrap, asDocument, onCite }: {
  path: string; preview: Preview; focusLine?: number; wrap: boolean; asDocument: boolean;
  onCite?: (lines: string) => void;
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
  return <>
    <FileCode key={path} path={path} text={preview.text} focusLine={focusLine} wrap={wrap} onCite={onCite} />
    {preview.truncated && <p className="hint">{tr("web.files.beginning", { size: formatSize(preview.size ?? 0) })}</p>}
  </>;
}

/** The path with its folders cut first, so the file's own name stays in view. */
function PathName({ path }: { path: string }) {
  const at = path.lastIndexOf("/") + 1;
  return <span className="crumb-path grow" title={path}>
    {at > 0 && <span className="crumb-dir">{path.slice(0, at)}</span>}<span className="crumb-name">{path.slice(at)}</span>
  </span>;
}

/** One file's content, with its git status and links to its diff and the call that used it. */
export function FilePreview({
  path, canRead, readFile, focusLine, status, usage, showCall, onKeep, onClose, openChanges, onReference,
  takesFocus = true,
}: {
  path: string;
  canRead: boolean;
  readFile: ReadFile;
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
  /** Adds the file to the message, or names some of its lines there. */
  onReference?: (path: string, lines?: string) => void;
}) {
  const tr = useT();
  const preview = useFileContent(path, canRead, readFile);
  const ref = useRef<HTMLElement>(null);
  const setting = useCodeWrap();
  const [ownWrap, setWrap] = useStoredSwitch(WRAP_KEY);
  const wrap = ownWrap ?? setting;
  const [source = false, setSource] = useStoredSwitch(SOURCE_KEY);
  // Both are written as text and meant to be looked at.
  const drawn = isMarkdown(path) || /\.svg$/i.test(path);
  // A line to go to only exists in the source, until the reader asks for the drawn file.
  const [drawnAt, setDrawnAt] = useState<string>();
  const place = `${path}:${focusLine}`;
  const atLine = focusLine !== undefined && drawnAt !== place;
  const asSource = source || atLine;
  const asDocument = drawn && !asSource;
  const switchSource = () => { setDrawnAt(place); setSource(!asSource); };
  const opened = useEffectEvent(() => { if (takesFocus) ref.current?.focus(); });
  useEffect(() => { opened(); }, [path]);

  const letter = status ? treeLetter(status) : "";
  const usageCall = usage && showCall ? usageCallId(usage) : undefined;
  const more = (): MenuEntry[] => {
    const items: MenuEntry[] = [
      { label: tr("web.files.copy_path"), icon: <Path size={13} />, onSelect: () => { copyText(path).catch(() => undefined); } },
    ];
    if (preview.text) items.unshift({ label: tr("web.files.copy_content"), icon: <Copy size={13} />,
      onSelect: () => { copyText(preview.text!).catch(() => undefined); } });
    if (usage && usageCall) items.push("separator", { label: tr("web.files.show_call"), hint: toolSummary(usage),
      icon: <ArrowUUpLeft size={13} />, onSelect: () => showCall?.(usageCall) });
    return items;
  };
  return <section ref={ref} tabIndex={-1} className="inspector-file-preview files-preview file-view"
    aria-label={tr("web.content_preview")}>
    <div className="pane-head files-preview-head">
      <PathName path={path} />
      {letter && <span className={`badge ${letter}`} title={status}>{letter}</span>}
      {status && <button type="button" className="icon-button sm" onClick={() => openChanges(path)}
        aria-label={tr("web.files.view_diff")} data-tip={tr("web.files.view_diff")} data-tip-pos="bottom">
        <GitDiff size={14} /></button>}
      {canRead && <OpenInEditor path={path} line={focusLine} />}
      {onReference && <button type="button" className="icon-button" onClick={() => onReference(path)}
        aria-label={tr("web.cite")} title={tr("web.cite")} data-tip={tr("web.cite")} data-tip-pos="bottom">
        <At size={14} aria-hidden="true" /></button>}
      {drawn && <button type="button" className={`icon-button sm${asSource ? " on" : ""}`}
        onClick={switchSource} aria-pressed={asSource} aria-label={tr("web.files.source")}
        data-tip={tr("web.files.source")} data-tip-pos="bottom"><Code size={14} aria-hidden="true" /></button>}
      {!asDocument && !preview.binary && <button type="button" className={`icon-button sm${wrap ? " on" : ""}`}
        onClick={() => setWrap(!wrap)} aria-pressed={wrap} aria-label={tr("web.code.wrap")}
        data-tip={tr("web.code.wrap")} data-tip-pos="bottom">
        <ArrowBendDownLeft size={14} aria-hidden="true" /></button>}
      <MenuButton className="icon-button sm" label={tr("web.files.more")} items={more}><DotsIcon size={14} /></MenuButton>
      {onKeep && <button type="button" className="icon-button sm" onClick={onKeep} aria-label={tr("web.files.keep_tab")}
        data-tip={tr("web.files.keep_tab_hint")} data-tip-pos="bottom"><PushPin size={14} aria-hidden="true" /></button>}
      {onClose && <button type="button" className="icon-button sm" onClick={onClose}
        aria-label={tr("web.files.close_file")} data-tip={tr("web.files.close_file")} data-tip-pos="bottom">
        <X size={14} aria-hidden="true" /></button>}
    </div>
    <PreviewBody path={path} preview={preview} focusLine={focusLine} wrap={wrap} asDocument={asDocument}
      onCite={onReference && ((lines) => onReference(path, lines))} />
  </section>;
}
