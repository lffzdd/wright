import { LogoMark } from "../../ui/chromeIcons";
import { Icon } from "../../ui/Icon";
import { useEffect, useState } from "react";
import { api } from "../../../api";
import { useT } from "../../../i18n";
import { PanelNotice, noteOf, type Notice } from "../shared";
import { ConfigurationBundle } from "./ConfigurationBundle";
import { present, type Entry, type SectionContext } from "./entries";

export function usageEntries(ctx: SectionContext): Entry[] {
  const budget = Number(ctx.runtime.item("llm.monthly_budget")?.value ?? 0);
  const alert = ctx.runtime.item("llm.budget_alert")?.value !== false;
  return present([
    { id: "usage", terms: ctx.tr("web.settings.section.usage"), node: <ModelUsage budget={budget} alert={alert} /> },
    ctx.row("llm.monthly_budget", {}, "budget"),
    ctx.row("llm.budget_alert", {}, "budget"),
  ]);
}

export function aboutEntries(ctx: SectionContext): Entry[] {
  return [
    { id: "release", terms: ctx.tr("web.settings.check_release"), node: <ReleaseCheck /> },
    { id: "backup", terms: ctx.tr("web.settings.bundle"), group: "bundle",
      node: <ConfigurationBundle projectId={ctx.projectId} onApplied={ctx.configurationApplied} /> },
  ];
}

function ModelUsage({ budget, alert }: { budget: number; alert: boolean }) {
  const tr = useT();
  const [usage, setUsage] = useState<Awaited<ReturnType<typeof api.modelUsage>> | null>(null);
  const [error, setError] = useState("");
  useEffect(() => {
    let alive = true;
    api.modelUsage().then((data) => { if (alive) setUsage(data); })
      .catch((reason: unknown) => { if (alive) setError(noteOf(reason).text); });
    return () => { alive = false; };
  }, []);
  if (error) return <p className="settings-problem" role="alert">{error}</p>;
  if (!usage) return <p className="hint" role="status">{tr("web.panel.loading")}</p>;
  const totals = usage.days.reduce((total, day) => ({
    cost: total.cost + day.cost_usd, tokens: total.tokens + day.tokens, requests: total.requests + day.requests,
    unknown: total.unknown + day.unknown, pending: total.pending + day.pending,
  }), { cost: 0, tokens: 0, requests: 0, unknown: 0, pending: 0 });
  const currency = new Intl.NumberFormat(undefined, { style: "currency", currency: "USD", maximumFractionDigits: 4 });
  const integer = new Intl.NumberFormat();
  const coverage = totals.unknown ? tr("web.settings.usage_unknown", { count: totals.unknown }) : "";
  return <div className="srow stack">
    <h3 className="set-sec-h">{tr("web.settings.usage_month", { month: usage.month })}</h3>
    <dl className="ustats">
      <div><dt>{tr("web.context.cost")}</dt><dd>{currency.format(totals.cost)}</dd></div>
      <div><dt>{tr("web.settings.usage_tokens")}</dt><dd>{integer.format(totals.tokens)}</dd></div>
      <div><dt>{tr("web.settings.usage_requests")}</dt><dd>{integer.format(totals.requests)}</dd></div>
    </dl>
    <p className="hint">{tr("web.settings.usage_coverage")} {coverage}</p>
    {totals.pending > 0 && <p className="hint">{tr("web.settings.usage_pending", { count: totals.pending })}</p>}
    {alert && budget > 0 && totals.cost >= budget * .8 &&
      <p className="settings-problem" role="status">{tr("web.settings.usage_budget_alert")}</p>}
    {usage.days.length > 0 && <ol className="ubars" aria-label={tr("web.settings.usage_daily")}>
      {usage.days.map((day) => <li key={day.day}>
        <time dateTime={day.day}>{day.day}</time>
        <meter max={Math.max(...usage.days.map((entry) => entry.cost_usd), 0.01)} value={day.cost_usd} />
        <span>{currency.format(day.cost_usd)}</span>
      </li>)}
    </ol>}
  </div>;
}

function ReleaseCheck() {
  const tr = useT();
  const [state, setState] = useState<Awaited<ReturnType<typeof api.release>> | null>(null);
  const [notice, setNotice] = useState<Notice>({ tone: "idle", text: "" });
  const check = async () => {
    setNotice({ tone: "busy", text: tr("web.panel.loading") });
    try {
      setState(await api.release());
      setNotice({ tone: "idle", text: "" });
    } catch (error) {
      setState(null);
      setNotice(noteOf(error));
    }
  };
  return <>
    <div className="settings-row srow about-card">
      <span className="logo" aria-hidden="true"><LogoMark size={20} /></span>
      <div className="row-txt">
        <strong className="ab-name">Wright</strong>
        {state && <div className="ab-ver mono">{tr("web.settings.release_current", { version: state.current })}</div>}
      </div>
      <button type="button" className="button sbtn" onClick={() => void check()} disabled={notice.tone === "busy"}>
        <Icon name="retry" size={14} />{tr("web.settings.check_release")}
      </button>
    </div>
    <PanelNotice notice={notice} />
    {state && <>
      <p role="status">{!state.latest ? tr("web.settings.no_release") : tr(
        state.available ? "web.settings.release_available" : "web.settings.release_current_latest", { version: state.latest },
      )}</p>
      {state.url && <a className="text-button" href={state.url} target="_blank" rel="noreferrer">
        {tr("web.settings.release_notes")} <Icon name="share" size={13} />
      </a>}
    </>}
  </>;
}
