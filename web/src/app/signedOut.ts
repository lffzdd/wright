import { t } from "../i18n";

const USUAL_PORT = "9744";

/** What opens this console signed in, typed in a terminal. */
export function openCommand(port = location.port): string {
  return port && port !== USUAL_PORT ? `wright open ${port}` : "wright open";
}

export const signedOutText = () => t("web.signed_out", { command: openCommand() });
