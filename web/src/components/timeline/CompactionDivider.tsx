import { ArrowsInSimple, CaretRight } from "@phosphor-icons/react";
import { MarkdownContent } from "../code/Markdown";
import { useT } from "../../i18n";

/** Marks where the conversation was summarized; the summary opens on demand. */
export function CompactionDivider({ text }: { text: string }) {
  const tr = useT();
  return <details className="compaction-divider">
    <summary>
      <span className="compaction-rule" aria-hidden="true" />
      <span className="compaction-label">
        <ArrowsInSimple size={12} aria-hidden="true" />{tr("web.compaction.label")}
        <CaretRight size={10} className="compaction-caret" aria-hidden="true" />
      </span>
      <span className="compaction-rule" aria-hidden="true" />
    </summary>
    <div className="compaction-body">
      <p className="hint">{tr("web.compaction.hint")}</p>
      <MarkdownContent content={text} />
    </div>
  </details>;
}
