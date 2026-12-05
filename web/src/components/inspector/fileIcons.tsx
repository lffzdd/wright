import { Code, Folder, Image } from "@phosphor-icons/react";
import { FilePageIcon, NotePageIcon } from "../ui/chromeIcons";
import { extOf, EXT_GROUPS } from "./filesModel";

/** Few, plain glyphs: brackets for code and config, a note for prose, a page for the rest. */
const CODE_GROUPS = new Set(["code", "style", "config"]);
export const FileIcon = ({ name }: { name: string }) => {
  const ext = extOf(name);
  const group = EXT_GROUPS[ext] ?? "other";
  const className = `ico files-icon ext-${ext === "lock" ? "lock" : group}`;
  if (CODE_GROUPS.has(group)) return <Code size={15} weight="bold" className={className} aria-hidden="true" />;
  if (group === "image") return <Image size={15} weight="bold" className={className} aria-hidden="true" />;
  // The page shapes are drawn locally: Phosphor's corners are too tight at this size.
  if (group === "doc") return <NotePageIcon className={className} />;
  return <FilePageIcon className={className} />;
};
/** Placeholder rows for a folder that is loading; they fade in late so quick loads do not flash. */
export const TreeSkeleton = ({ depth, label }: { depth: number; label: string }) => <div className="files-skeleton"
  role="status" style={{ paddingLeft: 8 + depth * 14 + 12 }}>
  <span className="sr-only">{label}</span>
  {[62, 44, 54].map((width) => <span key={width} className="files-skeleton-bar" aria-hidden="true" style={{ width: `${width}%` }} />)}
</div>;
/** Used in the session list only; tree folders read by their caret. */
export const FolderIcon = () => <Folder size={15} weight="bold" className="ico files-icon dir" aria-hidden="true" />;
export const highlightName = (name: string, needle: string) => {
  const query = needle.trim().toLowerCase();
  const index = query ? name.toLowerCase().indexOf(query) : -1;
  if (index < 0) return name;
  const end = index + query.length;
  return <>{name.slice(0, index)}<mark className="files-hit">{name.slice(index, end)}</mark>{name.slice(end)}</>;
};
