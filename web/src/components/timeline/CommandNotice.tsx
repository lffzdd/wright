import { useEffect, useState, type ReactNode } from "react";
import { api } from "../../api";
import { useT } from "../../i18n";
import { formatTokens } from "../../numbers";
import type { SessionSummary } from "../../types";
import { Icon } from "../ui/Icon";
import { useCopyFeedback } from "../../app/useCopyFeedback";

/** Notices that answer a command with more than a line; the terminals print them as text. */
export const CARD_NOTICES = new Set(["notice.status", "notice.help"]);

export function CommandNotice({ code, params, session }: {
  code: string; params: Record<string, string>; session: SessionSummary;
}) {
  return code === "notice.help" ? <HelpNotice /> : <StatusNotice params={params} session={session} />;
}

/** What the session is and what it used, for /status. */
function StatusNotice({ params, session }: { params: Record<string, string>; session: SessionSummary }) {
  const tr = useT();
  const { status: copied, copy } = useCopyFeedback(1800);
  const plan = session.interaction_mode && session.interaction_mode !== "agent";
  const mode = plan ? tr(`web.mode.${session.interaction_mode}`) : tr(`web.perm_short.${session.permission_mode || "default"}`);
  const tokens = (key: string) => formatTokens(Number(params[key] ?? 0));
  const rows: [string, ReactNode][] = [
    ["model", session.model],
    ["mode", mode],
    ["branch", session.branch_name],
    ["directory", <code key="directory">{params.directory}</code>],
    ["usage", Number(params.total) > 0
      && tr("web.status_card.tokens", { total: tokens("total"), sent: tokens("sent"), received: tokens("received") })],
    ["session", <span key="session" className="command-card-id"><code>{params.session}</code>
      <button type="button" className="icon-button" aria-label={tr("web.status_card.copy")}
        onClick={() => { void copy(params.session); }}>
        <Icon name={copied === "copied" ? "check" : "copy"} size={13} />
      </button></span>],
  ];
  return <section className="command-card" aria-label={tr("web.status_card.title")}>
    <h3>{tr("web.status_card.title")}</h3>
    <dl>{rows.filter(([, value]) => value).map(([key, value]) => <div key={key}>
      <dt>{tr(`web.status_card.${key}`)}</dt><dd>{value}</dd>
    </div>)}</dl>
  </section>;
}

type Command = Awaited<ReturnType<typeof api.commands>>[number];

/** The commands this page takes, for /help. */
function HelpNotice() {
  const tr = useT();
  const [commands, setCommands] = useState<Command[]>([]);
  useEffect(() => {
    let current = true;
    api.commands().then((found) => { if (current) setCommands(found); }).catch(() => undefined);
    return () => { current = false; };
  }, []);
  return <section className="command-card" aria-label={tr("web.help_card.title")}>
    <h3>{tr("web.help_card.title")}</h3>
    <dl>{commands.map((command) => <div key={command.name}>
      <dt><code>{command.name}</code></dt><dd>{command.description}</dd>
    </div>)}</dl>
    <p className="hint">{tr("web.help_card.more")}</p>
  </section>;
}
