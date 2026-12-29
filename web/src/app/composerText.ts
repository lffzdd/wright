import { withRequest } from "../components/composer/draft";
import type { Ask } from "../components/inspector/branch/BranchBar";
import type { UpdateDraft } from "./useDrafts";
import { focusComposer } from "./useWorkspaceLayout";

/** Puts text into the composer and focuses it; `uncover` closes what is over it on a narrow screen. */
export function composerText(selected: string | null, updateDraft: UpdateDraft, uncover: () => void) {
  const toComposer = (patch: Parameters<UpdateDraft>[1]) => {
    if (!selected) return;
    updateDraft(selected, patch);
    uncover();
    focusComposer();
  };
  const appendPrompt: Ask = (text, document) => toComposer((current) => withRequest(current, text, document));
  const setDraftCommand = (command: string) => toComposer((current) => ({ ...current, command }));
  return { toComposer, appendPrompt, setDraftCommand };
}
