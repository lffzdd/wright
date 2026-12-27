/** A file to upload, with the folders it was in: `rules/refund.md`. */
export type NamedFile = { name: string; file: File };

const SKIPPED = new Set(["node_modules", "__pycache__", "dist", "build", "target", "venv", "site-packages"]);

/** Everything that was dropped, folders included. Must be called while the drop event is handled. */
export async function droppedFiles(transfer: DataTransfer): Promise<NamedFile[]> {
  const entries = [...transfer.items].map((item) => item.webkitGetAsEntry?.()).filter((entry) => entry != null);
  if (!entries.length) return [...transfer.files].map((file) => ({ name: file.name, file }));
  return (await Promise.all(entries.map((entry) => filesIn(entry, "")))).flat();
}

function fileOf(entry: FileSystemFileEntry): Promise<File> {
  return new Promise((resolve, reject) => { entry.file(resolve, reject); });
}

async function filesIn(entry: FileSystemEntry, folder: string): Promise<NamedFile[]> {
  if (entry.name.startsWith(".")) return [];
  const name = folder + entry.name;
  if (entry.isFile) return [{ name, file: await fileOf(entry as FileSystemFileEntry) }];
  if (SKIPPED.has(entry.name)) return [];
  const reader = (entry as FileSystemDirectoryEntry).createReader();
  const found: NamedFile[] = [];
  // Each call returns a part, and an empty one at the end.
  for (;;) {
    const part = await new Promise<FileSystemEntry[]>((resolve, reject) => { reader.readEntries(resolve, reject); });
    if (!part.length) return found;
    for (const child of part) found.push(...await filesIn(child, `${name}/`));
  }
}
