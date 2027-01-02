import {
  BookOpen, Books, Bug, ChartBar, ChatCircleDots, Code, Compass, Cube, Detective, EnvelopeSimple, Flask, GitDiff, Globe,
  GraduationCap, Lightbulb, ListChecks, PaintBrush, PenNib, Rocket, Translate, Wrench, type Icon,
} from "@phosphor-icons/react";

/** The pictures a work can have, by the name its file gives. */
export const WORK_ICONS: Record<string, Icon> = {
  cube: Cube, code: Code, chat: ChatCircleDots, review: GitDiff, pen: PenNib, bug: Bug, book: BookOpen, books: Books,
  globe: Globe, chart: ChartBar, checks: ListChecks, idea: Lightbulb, search: Detective, compass: Compass,
  translate: Translate, paint: PaintBrush, mail: EnvelopeSimple, flask: Flask, learn: GraduationCap, rocket: Rocket,
  wrench: Wrench,
};
export const WORK_COLORS = ["gray", "blue", "green", "orange", "violet"] as const;

/** Its picture alone. */
export function WorkGlyph({ work, size }: { work?: { icon: string }; size: number }) {
  const Shown = WORK_ICONS[work?.icon ?? "cube"] ?? Cube;
  return <Shown size={size} weight="bold" aria-hidden="true" />;
}

/** The mark of a work: its picture on its colour. */
export function WorkIcon({ work, size = "small" }: {
  work?: { icon: string; color: string }; size?: "small" | "medium" | "large";
}) {
  const Shown = WORK_ICONS[work?.icon ?? "cube"] ?? Cube;
  const pixels = { small: 13, medium: 18, large: 28 }[size];
  return <span className={`work-icon ${size}`} data-color={work?.color ?? "gray"} aria-hidden="true">
    <Shown size={pixels} weight={size === "small" ? "bold" : "regular"} />
  </span>;
}
