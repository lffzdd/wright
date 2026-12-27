import { useEffect, useState } from "react";
import { api } from "../../../api";
import { useT } from "../../../i18n";
import type { MemorySummaryView } from "../../../types";
import { Icon } from "../../ui/Icon";
import type { MemoryKind } from "../memory/types";

const MEMORY_KINDS = [["facts", "file"], ["episodes", "history"], ["commitments", "bell"]] as const;

/** The three kinds of memory and how many there are; a row opens the memory page on that kind. */
export function MemoryKinds({ projectId, onOpen }: {
  projectId: string | null; onOpen?: (kind: MemoryKind) => void;
}) {
  const tr = useT();
  const [summary, setSummary] = useState<MemorySummaryView | null>(null);
  useEffect(() => {
    let alive = true;
    api.memorySummary(projectId).then((value) => {
      if (alive) setSummary(value);
    }).catch(() => {
      if (alive) setSummary(null);
    });
    return () => { alive = false; };
  }, [projectId]);
  return <div className="mem-kinds">
    {MEMORY_KINDS.map(([kind, icon]) => <button key={kind} type="button" className="mem-kind-row"
      disabled={!onOpen} onClick={() => onOpen?.(kind)}>
      <span className="mem-kind-icon" aria-hidden="true"><Icon name={icon} size={16} /></span>
      <span className="mem-kind-text"><b>{tr(`web.memory.tab.${kind}`)}</b><small>{tr(`web.memory.kinds.${kind}`)}</small></span>
      <span className="mem-kind-count">{summary?.[kind] ?? ""}</span>
      <Icon name="chevron" size={14} />
    </button>)}
  </div>;
}
