import { useT } from "../../../../i18n";
import type { InstructionFile } from "../../../../types";

type Tr = (key: string, values?: Record<string, string | number>) => string;

/** The file with its folder, which says whose it is; the whole path shows on hover. */
const shortPath = (path: string) => path.split(/[\\/]/).filter(Boolean).slice(-2).join("/");

const fileLabel = ({ path, personal }: InstructionFile, tr: Tr) =>
  personal ? tr("web.blocks.files_own") : shortPath(path);

/** Which files the project's instructions come from, on one line. */
export function filesText(files: InstructionFile[], tr: Tr): string {
  return files.map((file) => fileLabel(file, tr)).join(tr("web.tools.between"));
}

/** Each file with its share. */
export function InstructionFiles({ files }: { files: InstructionFile[] }) {
  const tr = useT();
  if (!files.length) return <li className="hint">{tr("web.blocks.files_none")}</li>;
  return files.map((file) => <li key={file.path} className="tool-prompt" title={file.path}>
    <span>{fileLabel(file, tr)}</span><span>{file.tokens.toLocaleString()}</span></li>);
}
