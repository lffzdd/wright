import type { BlockView } from "../../../../types";
import type { SectionId } from "../entries";

/** Where a block has settings of its own. */
export const SETUP_SECTION: Record<string, SectionId> = {
  memory: "memory", knowledge: "knowledge", skills: "skills", mcp: "mcp", images: "models",
};

/** Where the single tools of a block are switched. */
export const toolsSection = (id: string): SectionId => (id === "mcp" || id === "skills" ? id : "tools");

/** Where to go for what a block still lacks; undefined where nothing can be done about it. */
export function setupOf({ id, needs }: BlockView): SectionId | undefined {
  if (!needs || needs === "system") return undefined;
  return needs === "tools" ? toolsSection(id) : SETUP_SECTION[id] ?? "tools";
}
