import { CursorClick } from "@phosphor-icons/react";
import type { ReactNode } from "react";
import type { Quote } from "../quote/quotes";

/** A part of a page that goes with the message, with the number it has there. */
export function MarkChip({ mark, number, picture }: { mark: Quote; number: number; picture?: ReactNode }) {
  return <>
    {picture}
    <span className="mark-number">{picture ? number : <CursorClick size={12} aria-hidden="true" />}</span>
    <span>{mark.note || mark.label}</span>
  </>;
}
