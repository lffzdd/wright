import { Check, X } from "@phosphor-icons/react";

export function cardStatus(phase: string | undefined, failed: boolean) {
  if (phase === "running") return "running";
  if (failed) return "error";
  return phase === "succeeded" ? "done" : phase || "";
}

export function StatusGlyph({ status }: { status: string }) {
  if (status === "running") return <span className="spin" />;
  // A refused call says so on its tag.
  if (status === "error") return <X size={14} weight="bold" />;
  return status === "done" ? <Check size={14} weight="bold" /> : null;
}
