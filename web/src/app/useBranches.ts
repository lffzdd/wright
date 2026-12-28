import { useState } from "react";
import { api } from "../api";
import { confirmDialog, promptDialog } from "../components/ui/dialogs";
import { useT } from "../i18n";
import type { BranchView } from "../types";

/** The branches of the project checkout, read when they are asked for, and switching between them. */
export function useBranches({ projectId, uncommitted, onSwitched, onError }: {
  projectId: string | null;
  /** Uncommitted files in the checkout; null while unknown. */
  uncommitted: number | null;
  onSwitched: () => void;
  onError: (reason: unknown) => void;
}) {
  const tr = useT();
  const [known, setKnown] = useState<{ projectId: string; branches: BranchView[] } | null>(null);
  const [switching, setSwitching] = useState(false);
  const go = async (branch: string, create: boolean) => {
    if (!projectId) return;
    setSwitching(true);
    try {
      await api.switchBranch(projectId, branch, create);
    } catch (reason) {
      onError(reason);
    } finally {
      setSwitching(false);
      onSwitched();
    }
  };
  return {
    branches: known?.projectId === projectId ? known?.branches ?? null : null,
    switching,
    load: () => {
      if (!projectId) return;
      api.branches(projectId).then(({ branches }) => setKnown({ projectId, branches }), onError);
    },
    /** Uncommitted work goes along, so that is asked first. */
    switchTo: async (branch: string) => {
      const ok = uncommitted === 0 || await confirmDialog({
        title: tr("web.branches.switch_title", { branch }),
        message: uncommitted === null ? tr("web.branches.carry_unknown") : tr("web.branches.carry", { count: uncommitted }),
        confirmLabel: tr("web.branches.carry_confirm"),
      });
      if (ok) await go(branch, false);
    },
    create: (name: string) => go(name, true),
    askName: async (from: string) => {
      const name = await promptDialog({
        title: tr("web.branches.new_title"), message: tr("web.branches.new_help", { branch: from }),
        placeholder: tr("web.branches.new_placeholder"), confirmLabel: tr("web.branches.create"),
      });
      if (name?.trim()) await go(name.trim(), true);
    },
  };
}
