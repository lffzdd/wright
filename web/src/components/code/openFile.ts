import { createContext, useContext } from "react";
import type { EditorId } from "../../types";

/** Opens a file in the inspector's Files panel, optionally at a line. Null where no inspector exists. */
export type OpenFile = (path: string, line?: number) => void;

export type OpenEditorAction = {
  open: (path: string, line?: number, editor?: EditorId) => void;
  /** The code editor a plain click launches, or null for the system default / unknown. */
  resolved: EditorId | null;
  /** Supported code editors detected on this machine. */
  installed: EditorId[];
};

export const OpenFileContext = createContext<OpenFile | null>(null);
/** Opens a project file in the person's own editor, outside the page. */
export const OpenEditorContext = createContext<OpenEditorAction | null>(null);

export type FileResolverMeta = {
  /**
   * Returns the verified workspace-relative path, `null` if confirmed
   * nonexistent/ambiguous, or `undefined` if not yet resolved.
   */
  resolve: (rawPath: string) => string | null | undefined;
  requestResolve?: (rawPath: string) => void;
  /** Where the page gets a picture of the project from. */
  pictureUrl?: (path: string) => string;
};

const EMPTY_RESOLVER: FileResolverMeta = {
  resolve: () => undefined,
};

export const FileContext = createContext<FileResolverMeta>(EMPTY_RESOLVER);

export function useOpenFile(): OpenFile | null {
  return useContext(OpenFileContext);
}

export function useFileContext(): FileResolverMeta {
  return useContext(FileContext);
}
