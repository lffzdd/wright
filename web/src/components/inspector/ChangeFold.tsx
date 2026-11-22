import { CaretRight } from "@phosphor-icons/react";
import type { ReactNode } from "react";

/** A directory fold in the Changes list; it shares the file row's chevron and padding. */
export function ChangeFold({ className, title, open, children }: {
  className: string;
  title: ReactNode;
  open?: boolean;
  children: ReactNode;
}) {
  return <details className={`changes-fold ${className}`} open={open}>
    <summary>
      <CaretRight className="chev" size={14} aria-hidden="true" />
      <span className="changes-fold-title">{title}</span>
    </summary>
    <div className="changes-file-list">{children}</div>
  </details>;
}
