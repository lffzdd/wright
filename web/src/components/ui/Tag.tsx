import type { ReactNode } from "react";

/** A small label for a state or a property of what it stands beside. Nothing happens on a click: that is a button. */
export function Tag({ tone = "neutral", tip, children }: {
  tone?: "neutral" | "ok" | "warning" | "danger" | "accent"; tip?: string; children: ReactNode;
}) {
  return <span className={`tag tag-${tone}`} data-tip={tip}>{children}</span>;
}
