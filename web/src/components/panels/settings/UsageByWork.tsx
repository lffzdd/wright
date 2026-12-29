import { use } from "react";
import { WorksContext } from "../../../app/useWorks";
import { formatTokens } from "../../../numbers";
import { useT } from "../../../i18n";
import type { WorkUsageRow } from "../../../types";
import { WorkIcon } from "../../works/WorkIcon";

/** This month's usage per work, once any was recorded with one. */
export function UsageByWork({ rows }: { rows: WorkUsageRow[] }) {
  const tr = useT();
  const works = use(WorksContext);
  if (!rows.some((row) => row.work)) return null;
  const nameOf = (id: string) => {
    if (!id) return tr("web.usage.no_work");
    return works?.find(id)?.name ?? tr("web.usage.gone_work", { id });
  };
  return <div className="usage-models">
    <h4 className="usage-models-h">{tr("web.usage.by_work")}</h4>
    <div className="usage-models-scroll"><table>
      <thead><tr>
        <th scope="col">{tr("web.usage.work")}</th>
        <th scope="col">{tr("web.settings.usage_requests")}</th>
        <th scope="col" title={tr("web.usage.input_hint")}>{tr("web.context.input")}</th>
        <th scope="col" title={tr("web.usage.output_hint")}>{tr("web.context.output")}</th>
        <th scope="col">{tr("web.usage.together")}</th>
      </tr></thead>
      <tbody>{rows.map((row) => {
        const work = row.work ? works?.find(row.work) : undefined;
        return <tr key={row.work}>
          <th scope="row"><span className="usage-model">
            {work && <WorkIcon work={work} />}<span className="usage-model-name">{nameOf(row.work)}</span>
          </span></th>
          <td>{row.requests}</td>
          <td>{formatTokens(row.input_tokens)}</td>
          <td>{formatTokens(row.output_tokens)}</td>
          <td>{formatTokens(row.tokens)}</td>
        </tr>;
      })}</tbody>
    </table></div>
  </div>;
}
