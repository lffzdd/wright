import { useCallback, useEffect, useRef, useState } from "react";
import { api } from "../../../api";
import { useT } from "../../../i18n";
import { noteOf, type Notice } from "../shared";
import { changesOf, snapshotOf } from "./snapshot";
import type { Change, MemorySnapshot, RunAction } from "./types";

const IDLE: Notice = { tone: "idle", text: "" };

/** The memory one project sees, and changes to it; one change runs at a time. */
export function useMemory(projectId: string | null) {
  const tr = useT();
  const [data, setData] = useState<MemorySnapshot | null>(null);
  const [notice, setNotice] = useState<Notice>(IDLE);
  const generation = useRef(0);
  const pending = useRef(false);

  const load = useCallback(async () => {
    const request = ++generation.current;
    if (!projectId) return;
    try {
      const snapshot = snapshotOf(await api.memory(projectId));
      if (request !== generation.current) return;
      setData(snapshot);
      setNotice(IDLE);
    } catch (error) {
      if (request === generation.current) setNotice(noteOf(error));
    }
  }, [projectId]);
  useEffect(() => {
    pending.current = false;
    setData(null);
    setNotice(projectId ? { tone: "busy", text: tr("web.panel.loading") } : IDLE);
    void load();
    return () => { generation.current += 1; };
  }, [load, projectId, tr]);

  const run: RunAction = async (action) => {
    if (pending.current) return false;
    pending.current = true;
    try {
      await action();
      await load();
      return true;
    } catch (error) {
      setNotice(noteOf(error));
      return false;
    } finally {
      pending.current = false;
    }
  };
  return { data, notice, run };
}

/** What happened to one memory, newest first; read again when `data` changes. */
export function useItemChanges(projectId: string, id: string, data: unknown): Change[] {
  const [changes, setChanges] = useState<Change[]>([]);
  useEffect(() => {
    let current = true;
    api.memoryItemChanges(projectId, id).then((raw) => {
      if (current) setChanges(changesOf(raw));
    }).catch(() => undefined);
    return () => { current = false; };
  }, [projectId, id, data]);
  return changes;
}
