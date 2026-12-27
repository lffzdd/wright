import { useEffect, useRef, useState } from "react";

export type FileContent = {
  content: string;
  binary?: boolean;
  /** Where the page can load it from, when it is a picture. */
  picture?: string;
  /** Changes with the file, so an unchanged one is not sent again. */
  version?: string;
  unchanged?: boolean;
  /** Only the beginning was sent; `size` is the whole file in bytes. */
  truncated?: boolean;
  size?: number;
};
export type ReadFile = (path: string, known?: string) => Promise<FileContent>;

export type Preview = {
  text?: string; binary?: boolean; error?: string; picture?: string; truncated?: boolean; size?: number;
};

/** How often an open file is looked at again, as an editor follows a file that changes on disk. */
const FOLLOW_MS = 2_000;

/** The file's content, kept up to date while the page is in view. */
export function useFileContent(path: string, canRead: boolean, readFile: ReadFile): Preview {
  const [preview, setPreview] = useState<Preview & { path: string }>({ path });
  const known = useRef<string | undefined>(undefined);
  useEffect(() => {
    let current = true;
    let reading = false;
    let failed = false;
    known.current = undefined;
    setPreview({ path });
    if (!canRead) return;
    const read = () => {
      if (reading) return;
      reading = true;
      readFile(path, known.current).then((file) => {
        if (!current || file.unchanged) return;
        failed = false;
        known.current = file.version;
        setPreview({
          path, text: file.binary ? "" : file.content, binary: !!file.binary, truncated: file.truncated, size: file.size,
          // The address stays the same when the picture changes, and the browser keeps what it has.
          picture: file.picture && file.version ? `${file.picture}&v=${encodeURIComponent(file.version)}` : file.picture,
        });
      }).catch((error) => {
        if (!current) return;
        known.current = undefined;
        failed = true;
        setPreview({ path, error: error instanceof Error ? error.message : String(error) });
      }).finally(() => { reading = false; });
    };
    const follow = () => {
      // Without a version every look would send the whole file. One that could not be read may be back.
      if (document.visibilityState === "visible" && (known.current || failed)) read();
    };
    read();
    const timer = window.setInterval(follow, FOLLOW_MS);
    document.addEventListener("visibilitychange", follow);
    return () => {
      current = false;
      window.clearInterval(timer);
      document.removeEventListener("visibilitychange", follow);
    };
  }, [path, canRead, readFile]);
  return preview.path === path ? preview : {};
}
