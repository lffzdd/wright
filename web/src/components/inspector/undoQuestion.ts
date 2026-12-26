import type { t } from "../../i18n";
import type { ReviewChange } from "../../types";

/** What to ask before taking back a session's edits: what happens, then what the person might lose. */
export function undoQuestion(targets: { review?: ReviewChange }[], paths: string[], tr: typeof t) {
  const many = paths.length > 1;
  const byCommand = targets.some((row) => row.review?.calls?.some((call) => call.tool_name === "shell"));
  return {
    title: many
      ? tr("web.changes.undo_title_many", { count: paths.length })
      : tr("web.changes.undo_title", { path: paths[0] }),
    message: [
      many ? `${paths.join("\n")}\n` : "",
      tr("web.changes.undo_help"),
      many ? tr("web.changes.undo_help_many") : "",
      byCommand ? tr("web.changes.undo_shell") : "",
    ].filter(Boolean).join("\n"),
    confirmLabel: tr("web.changes.undo_do"),
  };
}
