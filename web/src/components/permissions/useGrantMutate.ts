import { useRef, useState } from "react";
import { ApiError, api } from "../../api";
import { useT } from "../../i18n";
import type { Grants } from "../../types";
import { useWake } from "../inspector/wake";

export function useGrantMutate(sessionId: string, update: (value: Grants) => void) {
  const tr = useT();
  const wake = useWake();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const changing = useRef(false);
  const revision = useRef(0);
  const mutate = async (operation: () => Promise<Grants>, success: string) => {
    if (changing.current) return;
    changing.current = true; revision.current++;
    setBusy(true); setError(""); setNotice("");
    try {
      await wake();
      update(await operation());
      setNotice(tr(success));
      return true;
    } catch (caught) {
      if (caught instanceof ApiError && caught.status === 409) {
        setError(tr("web.permission_conflict"));
        if (caught.latest) update(caught.latest);
        else await api.grants(sessionId).then(update).catch(() => undefined);
      } else {
        setError(caught instanceof Error ? caught.message : String(caught));
        await api.grants(sessionId).then(update).catch(() => undefined);
      }
    } finally {
      revision.current++; changing.current = false; setBusy(false);
    }
    return false;
  };
  return { mutate, busy, error, notice, revision, changing };
}
