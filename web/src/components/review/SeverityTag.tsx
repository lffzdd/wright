import { useT } from "../../i18n";
import type { Severity } from "./findings";

export function SeverityTag({ severity }: { severity: Severity }) {
  const tr = useT();
  return <span className="severity" data-severity={severity}>{tr(`web.review.severity.${severity}`)}</span>;
}
