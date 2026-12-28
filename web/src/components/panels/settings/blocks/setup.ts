import type { SectionId } from "../entries";

/** Where a block has settings of its own. */
export const SETUP_SECTION: Record<string, SectionId> = {
  memory: "memory", knowledge: "knowledge", skills: "plugins", mcp: "mcp", images: "models", web: "tools", browser: "tools",
};
