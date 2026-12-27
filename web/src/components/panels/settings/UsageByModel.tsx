import { formatTokens } from "../../../numbers";
import { useT } from "../../../i18n";
import type { ModelUsageRow, ProviderStatus } from "../../../types";
import { ProviderMark } from "../../models/modelGroups";
import { CacheRate } from "../../ui/CacheRate";

const BILLING = { plan: "web.usage.billing.plan", key: "web.usage.billing.key", free: "web.usage.billing.free" };

function Cost({ row, currency }: { row: ModelUsageRow; currency: Intl.NumberFormat }) {
  const tr = useT();
  if (row.billing === "plan" || row.billing === "free") return <>{tr("web.context.no_charge")}</>;
  if (row.unknown >= row.requests) return <>—</>;
  return <>{currency.format(row.cost_usd)}{row.unknown > 0 && <small> *</small>}</>;
}

/**
 * This month's usage per model: which model took the tokens, how much of its input the
 * provider's cache served, how much output went to reasoning, and how each one is billed.
 */
export function UsageByModel({ rows, currency, providers }: {
  rows: ModelUsageRow[];
  currency: Intl.NumberFormat;
  providers?: ProviderStatus[];
}) {
  const tr = useT();
  if (!rows.length) return null;
  const providerNames = new Map((providers ?? []).map((item) => [item.id, item.name]));
  return <div className="usage-models">
    <h4 className="usage-models-h">{tr("web.usage.by_model")}</h4>
    <div className="usage-models-scroll"><table>
      <thead><tr>
        <th scope="col">{tr("web.usage.model")}</th>
        <th scope="col">{tr("web.settings.usage_requests")}</th>
        <th scope="col" title={tr("web.usage.input_hint")}>{tr("web.context.input")}</th>
        <th scope="col" title={tr("web.usage.output_hint")}>{tr("web.context.output")}</th>
        <th scope="col">{tr("web.context.cost")}</th>
      </tr></thead>
      <tbody>{rows.map((row) => {
        const billing = BILLING[row.billing as keyof typeof BILLING];
        return <tr key={`${row.provider}/${row.model}/${row.billing}`}>
          <th scope="row">
            <span className="usage-model">
              <ProviderMark providerId={row.provider} providerName={providerNames.get(row.provider) ?? row.provider} />
              <span className="usage-model-name">{row.model || tr("web.usage.unrecorded")}</span>
              {billing && <span className="usage-billing" data-billing={row.billing}>{tr(billing)}</span>}
            </span>
          </th>
          <td>{row.requests}</td>
          <td>
            {formatTokens(row.input_tokens)}
            <CacheRate className="usage-sub" cached={row.cache_read_tokens} input={row.input_tokens}
              requests={row.requests} />
          </td>
          <td>
            {formatTokens(row.output_tokens)}
            {row.reasoning_tokens > 0 && <small className="usage-sub">
              {tr("web.usage.reasoning", { count: formatTokens(row.reasoning_tokens) })}</small>}
          </td>
          <td><Cost row={row} currency={currency} /></td>
        </tr>;
      })}</tbody>
    </table></div>
  </div>;
}
