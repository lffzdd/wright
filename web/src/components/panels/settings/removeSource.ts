import type { useT } from "../../../i18n";
import type { KnowledgeSourceView, KnowledgeWhere } from "../../../types";
import { confirmDialog } from "../../ui/dialogs";
import type { Knowledge } from "./useKnowledge";

/** Take a source out after asking; true when it is gone. */
export async function removeSource(
  tr: ReturnType<typeof useT>, knowledge: Knowledge, where: KnowledgeWhere, source: KnowledgeSourceView,
): Promise<boolean> {
  const copy = source.kind !== "path";
  const title = tr("web.knowledge.remove_confirm", { name: source.name });
  const message = tr(copy ? "web.knowledge.remove_copy" : "web.knowledge.remove_path");
  return await confirmDialog({ title, message, danger: copy }) && await knowledge.remove(where, source.id);
}
