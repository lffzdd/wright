import { json } from "../../../api";

export type ImportTool = { key: string; name: string };
export type ImportItem = {
  id: string; kind: string; title: string; detail: string; present: boolean; project: string; updated_at: number | null;
};
export type ImportPreview = {
  tool: string; name: string; items: ImportItem[]; left_out: Array<{ what: string; reason: string; detail: string }>;
};
export type ImportResult = { imported: ImportItem[]; failed: Array<ImportItem & { error: string }> };

const base = (projectId: string | null) => (
  projectId ? `/api/v1/workspaces/${encodeURIComponent(projectId)}/settings/import` : "/api/v1/settings/import"
);

export const importTools = (projectId: string | null) => json<{ tools: ImportTool[] }>(base(projectId));
export const previewImport = (projectId: string | null, tool: string) => json<ImportPreview>(`${base(projectId)}/${tool}`);
export const takeImport = (projectId: string | null, tool: string, items: string[]) => (
  json<ImportResult>(`${base(projectId)}/${tool}`, { method: "POST", body: JSON.stringify({ items }) })
);
