import { useState } from "react";
import { confirmDialog } from "../components/ui/dialogs";
import type { MenuAction } from "../components/ui/Menu";
import { useT } from "../i18n";
import type { SessionSummary } from "../types";

/** Moves a session and shows it, or says why it could not. */
export type MoveSession = (sessionId: string, to: "local" | "worktree", carry: boolean) => Promise<void>;

/** The way for a session to go on in the project checkout or in a worktree of its own; empty where there is none. */
export function useMoveSession({ session, git, uncommitted, busy: working, move }: {
  session: SessionSummary | undefined;
  git: boolean;
  /** Uncommitted files where the session works; null while unknown. */
  uncommitted: number | null;
  /** Whether the session works right now. */
  busy: boolean;
  move: MoveSession;
}): MenuAction[] {
  const tr = useT();
  const [moving, setMoving] = useState(false);
  if (!session || !git) return [];
  const isolated = session.environment === "worktree";
  const target = isolated ? "local" : "worktree";
  const busy = moving || working;
  const ask = async () => {
    let carry = true;
    const ok = await confirmDialog({
      title: tr(`web.move.to_${target}`),
      message: tr(`web.move.to_${target}_message`, { branch: session.branch_name ?? "" }),
      confirmLabel: tr("web.move.confirm"),
      check: !isolated && uncommitted !== 0
        ? { label: tr("web.move.carry"), initial: true, onChange: (checked) => { carry = checked; } } : undefined,
    });
    if (!ok) return;
    setMoving(true);
    await move(session.session_id, target, carry).finally(() => setMoving(false));
  };
  return [{
    label: tr(`web.move.to_${target}`), hint: tr(busy ? "web.move.busy" : `web.move.to_${target}_hint`),
    disabled: busy, onSelect: () => { void ask(); },
  }];
}
