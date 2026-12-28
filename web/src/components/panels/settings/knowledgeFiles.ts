import type { KnowledgeFilesView } from "../../../types";

type Document = KnowledgeFilesView["documents"][number];
type Skipped = KnowledgeFilesView["skipped"][number];
export type Listing = { folders: Array<{ name: string; count: number }>; files: Array<{ name: string; size: number }> };

const MEDIA = /\.(png|jpe?g|gif|webp|svg|ico|bmp|tiff?|heic|mp4|mov|webm|avi|mkv|mp3|wav|m4a|ogg)$/i;
const MB = 1_000_000;

export function sizeText(bytes: number): string {
  return bytes >= MB ? `${(bytes / MB).toFixed(1)} MB` : `${Math.max(1, Math.round(bytes / 1_000))} KB`;
}

const byName = (a: { name: string }, b: { name: string }) => a.name.localeCompare(b.name, undefined, { numeric: true });

/** What is directly in one folder, given as "a/b" or "" for the top; subfolders count everything below them. */
export function listing(documents: Document[], folder: string): Listing {
  const prefix = folder ? `${folder}/` : "";
  const folders = new Map<string, number>();
  const files: Listing["files"] = [];
  for (const { path, size } of documents) {
    if (!path.startsWith(prefix)) continue;
    const [name, ...below] = path.slice(prefix.length).split("/");
    if (below.length) folders.set(name, (folders.get(name) ?? 0) + 1);
    else files.push({ name, size });
  }
  return { folders: [...folders].map(([name, count]) => ({ name, count })).sort(byName), files: files.sort(byName) };
}

/** The files that were left out by reason, the largest group first; media apart from other binary files. */
export function leftOut(skipped: Skipped[]): Array<{ reason: string; paths: string[] }> {
  const groups = new Map<string, string[]>();
  for (const { path, reason } of skipped) {
    const why = reason === "binary" && MEDIA.test(path) ? "media" : reason;
    groups.set(why, [...groups.get(why) ?? [], path]);
  }
  return [...groups].map(([reason, paths]) => ({ reason, paths })).sort((a, b) => b.paths.length - a.paths.length);
}
