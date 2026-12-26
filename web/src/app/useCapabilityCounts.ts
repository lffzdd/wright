import { useCallback, useEffect, useRef, useState } from "react";
import { api } from "../api";

export type CapabilityCounts = { memory: number | null; skills: number | null; schedules: number | null };

/**
 * Counts shown next to Memory, Skills and Schedules in the sidebar. They belong
 * to the workspace, so they show even with no task open; they reload when a
 * capability page closes or mutates data, so sidebar badges stay live.
 */
export function useCapabilityCounts(
  projectId: string, pageOpen: boolean,
): { counts: CapabilityCounts; refresh: () => void } {
  const [counts, setCounts] = useState<CapabilityCounts>({ memory: null, skills: null, schedules: null });
  const [version, setVersion] = useState(0);
  const synced = useRef(0);
  const refresh = useCallback(() => setVersion((n) => n + 1), []);
  useEffect(() => {
    const manual = version !== synced.current;
    synced.current = version;
    if (pageOpen && !manual) return;
    if (!projectId) {
      setCounts({ memory: null, skills: null, schedules: null });
      return;
    }
    let current = true;
    const loadCounts = async () => {
      const [memoryResult, skillsResult, schedulesResult] = await Promise.allSettled([
        api.memory(projectId),
        api.skillFiles(projectId),
        api.projectSchedules(projectId),
      ]);
      if (!current) return;
      const memory = memoryResult.status === "fulfilled" ? memoryResult.value : null;
      const facts = Array.isArray(memory?.facts) ? memory.facts as Array<Record<string, unknown>> : [];
      const commitments = Array.isArray(memory?.commitments)
        ? memory.commitments as Array<Record<string, unknown>>
        : [];
      setCounts({
        memory: memoryResult.status === "fulfilled"
          ? facts.filter((fact) => fact.status === "active" || fact.status === "quarantined").length
            + commitments.filter((item) => item.status === "open").length
          : null,
        skills: skillsResult.status === "fulfilled"
          ? (skillsResult.value.skills ?? []).filter((skill) => skill.enabled && !skill.shadowed && !skill.error).length
          : null,
        schedules: schedulesResult.status === "fulfilled" ? schedulesResult.value.length : null,
      });
    };
    void loadCounts();
    return () => { current = false; };
  }, [projectId, pageOpen, version]);
  return { counts, refresh };
}
