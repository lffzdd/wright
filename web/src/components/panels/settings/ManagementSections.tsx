import { formatTokens } from "../../../numbers";
import { LogoMark } from "../../ui/chromeIcons";
import { Icon } from "../../ui/Icon";
import { useEffect, useState, type CSSProperties } from "react";
import { api } from "../../../api";
import { getLocale, useT } from "../../../i18n";
import type { ModelUsageView, ProviderStatus } from "../../../types";
import { PanelNotice, noteOf, type Notice } from "../shared";
import { ConfigurationBundle } from "./ConfigurationBundle";
import { present, type Entry, type SectionContext } from "./entries";
import { TextSetting } from "./fields";
import { cacheShare } from "../../ui/CacheRate";
import { monthName } from "./monthName";
import { UsageByModel } from "./UsageByModel";

export function usageEntries(ctx: SectionContext): Entry[] {
  const budgetItem = ctx.runtime.item("llm.monthly_budget");
  const budget = Number(budgetItem?.value ?? 0);
  const alert = ctx.runtime.item("llm.budget_alert")?.value !== false;
  const providers = ctx.runtime.view?.models?.providers;
  return present([
    { id: "usage", terms: ctx.tr("web.settings.section.usage"),
      node: <ModelUsage budget={budget} alert={alert} providers={providers} /> },
    budgetItem && ctx.row("llm.monthly_budget", {
      control: (props) => <TextSetting item={budgetItem} {...props} prefix="$" />,
    }, "budget"),
    ctx.row("llm.budget_alert", {}, "budget"),
  ]);
}

export function aboutEntries(ctx: SectionContext): Entry[] {
  return [
    { id: "release", terms: ctx.tr("web.settings.check_release"),
      node: <ReleaseCheck app={ctx.runtime.view?.app} /> },
    { id: "backup", terms: ctx.tr("web.settings.bundle"), group: "bundle",
      node: <ConfigurationBundle projectId={ctx.projectId} onApplied={ctx.configurationApplied} /> },
  ];
}

function shortDay(day: string): string {
  return /^\d{4}-\d{2}-\d{2}$/.test(day) ? day.slice(5).replace("-", "/") : day;
}

function formatTokenCount(count: number, integer: Intl.NumberFormat): string {
  return count >= 10_000 ? formatTokens(count) : integer.format(count);
}

function summarizeUsage(usage: ModelUsageView): NonNullable<ModelUsageView["totals"]> {
  if (usage.totals) return usage.totals;
  return usage.days.reduce((total, day) => ({
    cost_usd: total.cost_usd + day.cost_usd,
    tokens: total.tokens + day.tokens,
    input_tokens: total.input_tokens + (day.input_tokens ?? 0),
    output_tokens: total.output_tokens + (day.output_tokens ?? 0),
    requests: total.requests + day.requests,
    sessions: 0,
    avg_session_minutes: null as number | null,
    unknown: total.unknown + (day.unknown ?? 0),
    reserved_usd: total.reserved_usd + (day.reserved_usd ?? 0),
    pending: total.pending + (day.pending ?? 0),
  }), {
    cost_usd: 0, tokens: 0, input_tokens: 0, output_tokens: 0, requests: 0,
    sessions: 0, avg_session_minutes: null as number | null, unknown: 0, reserved_usd: 0, pending: 0,
  });
}

function deltaTone(delta: number): string {
  if (delta > 0) return " up";
  if (delta < 0) return " down";
  return "";
}

/** Each day's cost, or its tokens when no day has a price, as with a ChatGPT plan. */
function UsageChart({ usage, currency, integer }: {
  usage: ModelUsageView;
  currency: Intl.NumberFormat;
  integer: Intl.NumberFormat;
}) {
  const tr = useT();
  const recent = Boolean(usage.recent_days?.length);
  const days = recent ? usage.recent_days! : usage.days;
  if (!days.length) return null;
  const priced = days.some((day) => day.cost_usd > 0) || !days.some((day) => day.tokens > 0);
  const valueOf = (day: { cost_usd: number; tokens: number }) => priced ? day.cost_usd : day.tokens;
  const shown = (value: number) => priced ? currency.format(value) : formatTokenCount(value, integer);
  const title = tr(`web.settings.usage_daily${priced ? "" : "_tokens"}${recent ? "_14" : ""}`);
  const peak = days.reduce((max, day) => Math.max(max, valueOf(day)), 0);
  const scale = Math.max(peak, 0.01);
  const axisDays = days.length <= 2
    ? days.map((day) => shortDay(day.day))
    : [
      shortDay(days[0].day),
      shortDay(days[Math.floor(days.length / 2)].day),
      shortDay(days[days.length - 1].day),
    ];
  return <div className="chart">
    <div className="chart-h">
      <span>{title}</span>
      <span className="mono">{tr("web.settings.usage_peak", { value: shown(peak) })}</span>
    </div>
    <ol className="ubars" aria-label={title}>
      {days.map((day, index) => {
        const pct = peak > 0 ? (valueOf(day) / scale) * 100 : 0;
        const tip = `${shortDay(day.day)} · ${shown(valueOf(day))}`;
        const today = index === days.length - 1;
        return <li key={day.day}>
          <div className={`ubar${today ? " today" : ""}`} data-tip={tip} aria-label={tip}
            style={{ "--h": `${pct.toFixed(1)}%`, "--d": `${index * 25}ms` } as CSSProperties} />
        </li>;
      })}
    </ol>
    <div className="ubars-x" aria-hidden="true">
      {axisDays.map((label, index) => <span key={`${index}-${label}`}>{label}</span>)}
    </div>
  </div>;
}

function BudgetMeter({ cost, budget, projected, alert, currency }: {
  cost: number; budget: number; projected: number; alert: boolean; currency: Intl.NumberFormat;
}) {
  const tr = useT();
  if (budget <= 0) {
    if (projected <= 0) return null;
    return <p className="meter-s">{tr("web.settings.usage_forecast", { value: currency.format(projected) })}</p>;
  }
  const budgetPct = (cost / budget) * 100;
  let meterTone = "";
  if (budgetPct >= 100) meterTone = " over";
  else if (budgetPct >= 80) meterTone = " warn";
  const forecastWarn = projected > budget;
  return <div className="budget-meter">
    <div className="meter-h">
      <span>{tr("web.settings.usage_budget_used")} <b>{currency.format(cost)}</b> / {currency.format(budget)}</span>
      <span>{Math.round(budgetPct)}%</span>
    </div>
    <div className={`meter${meterTone}`} role="progressbar" aria-valuenow={Math.round(budgetPct)}
      aria-valuemin={0} aria-valuemax={100}>
      <i style={{ "--w": `${Math.min(100, budgetPct)}%` } as CSSProperties} />
    </div>
    {projected > 0 && <p className={`meter-s${forecastWarn ? " warn-t" : ""}`}>
      {tr("web.settings.usage_forecast", { value: currency.format(projected) })}
    </p>}
    {alert && budgetPct >= 80 && <p className="meter-s warn-t" role="status">{tr("web.settings.usage_budget_alert")}</p>}
  </div>;
}

function ModelUsage({ budget, alert, providers }: {
  budget: number; alert: boolean; providers?: ProviderStatus[];
}) {
  const tr = useT();
  const [usage, setUsage] = useState<ModelUsageView | null>(null);
  const [error, setError] = useState("");
  useEffect(() => {
    let alive = true;
    api.modelUsage().then((data) => { if (alive) setUsage(data); })
      .catch((reason: unknown) => { if (alive) setError(noteOf(reason).text); });
    return () => { alive = false; };
  }, []);
  if (error) return <p className="settings-problem" role="alert">{error}</p>;
  if (!usage) return <p className="hint" role="status">{tr("web.panel.loading")}</p>;
  const totals = summarizeUsage(usage);
  const currency = new Intl.NumberFormat(getLocale(), { style: "currency", currency: "USD", maximumFractionDigits: 2 });
  const integer = new Intl.NumberFormat();
  const change = usage.comparison?.delta_pct ?? null;
  // Compared with a month of next to nothing, a percentage says nothing.
  const delta = change !== null && change < 1000 ? change : null;
  const deltaLabel = delta === null ? "" : tr("web.settings.usage_vs_last_month", {
    delta: `${delta > 0 ? "+" : ""}${Math.round(delta)}%`,
  });
  const hasSplit = totals.input_tokens + totals.output_tokens > 0;
  const splitLabel = hasSplit ? tr("web.settings.usage_token_split", {
    input: formatTokenCount(totals.input_tokens, integer),
    output: formatTokenCount(totals.output_tokens, integer),
  }) : "";
  const share = cacheShare(totals.cache_read_tokens ?? 0, totals.input_tokens);
  const cacheLabel = [
    share !== null && totals.cache_read_tokens ? tr("web.usage.cached", { percent: share }) : "",
    totals.reasoning_tokens ? tr("web.usage.reasoning", { count: formatTokens(totals.reasoning_tokens) }) : "",
  ].filter(Boolean).join(" · ");
  const showSessions = totals.sessions > 0 || totals.requests === 0;
  let durationLabel = "";
  if (showSessions && totals.avg_session_minutes !== null) {
    durationLabel = totals.avg_session_minutes < 1
      ? tr("web.settings.usage_avg_under_min")
      : tr("web.settings.usage_avg_min", { minutes: Math.round(totals.avg_session_minutes) });
  }
  const projected = usage.forecast?.projected_cost_usd ?? 0;
  // Nothing is priced: a zero would read as free.
  const costUnknown = totals.cost_usd === 0 && totals.unknown > 0;
  const coverage = totals.unknown ? tr("web.settings.usage_unknown", { count: totals.unknown }) : "";
  return <div className="srow stack">
    <h3 className="set-sec-h">{tr("web.settings.usage_month", { month: monthName(usage.month) })}</h3>
    <dl className="ustats">
      <div className="ustat">
        <dt className="ustat-l">{tr("web.context.cost")}</dt>
        <dd className="ustat-v">{costUnknown ? "—" : currency.format(totals.cost_usd)}</dd>
        {costUnknown && <dd className="ustat-s">{tr("web.settings.usage_no_price")}</dd>}
        {delta !== null && <dd className={`ustat-s${deltaTone(delta)}`}>{deltaLabel}</dd>}
      </div>
      <div className="ustat">
        <dt className="ustat-l">{tr("web.settings.usage_tokens")}</dt>
        <dd className="ustat-v">{formatTokenCount(totals.tokens, integer)}</dd>
        {splitLabel && <dd className="ustat-s">{splitLabel}</dd>}
        {cacheLabel && <dd className="ustat-s">{cacheLabel}</dd>}
      </div>
      <div className="ustat">
        <dt className="ustat-l">{tr(showSessions ? "web.settings.usage_sessions" : "web.settings.usage_requests")}</dt>
        <dd className="ustat-v">{integer.format(showSessions ? totals.sessions : totals.requests)}</dd>
        {durationLabel && <dd className="ustat-s">{durationLabel}</dd>}
      </div>
    </dl>
    <UsageChart usage={usage} currency={currency} integer={integer} />
    <UsageByModel rows={usage.models ?? []} currency={currency} providers={providers} />
    <BudgetMeter cost={totals.cost_usd} budget={budget} projected={projected} alert={alert} currency={currency} />
    <p className="hint">{tr("web.settings.usage_coverage")} {coverage}</p>
    {totals.pending > 0 && <p className="hint">{tr("web.settings.usage_pending", { count: totals.pending })}</p>}
  </div>;
}

function ReleaseCheck({ app }: { app?: { version: string; platform: string } }) {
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
  const version = state?.current ?? app?.version;
  const meta = [version && `v${version}`, app?.platform].filter(Boolean).join(" · ");
  return <>
    <div className="settings-row srow about-card">
      <span className="logo" aria-hidden="true"><LogoMark size={20} /></span>
      <div className="row-txt">
        <strong className="ab-name">Wright</strong>
        <div className="ab-ver mono">
          {meta && <span>{meta}</span>}
          {meta && <span aria-hidden="true">·</span>}
          <a className="ab-repo" href="https://github.com/lffzdd/wright" target="_blank" rel="noreferrer">
            GitHub
          </a>
        </div>
      </div>
      <button type="button" className="button sbtn" onClick={() => void check()} disabled={notice.tone === "busy"}>
        <Icon name="retry" size={14} />{tr("web.settings.check_release")}
      </button>
    </div>
    <PanelNotice notice={notice} />
    {state && <div className="about-release" role="status">
      <span className={state.available ? "ab-update" : "hint"}>
        {!state.latest ? tr("web.settings.no_release") : tr(
          state.available ? "web.settings.release_available" : "web.settings.release_current_latest",
          { version: state.latest },
        )}
      </span>
      {state.url && <a className="text-button" href={state.url} target="_blank" rel="noreferrer">
        {tr("web.settings.release_notes")} <Icon name="share" size={12} />
      </a>}
    </div>}
  </>;
}
