/** What the page calls a tool, and what it is for. A tool of an MCP server keeps its own name. */
export function toolText(tool: string, tr: (key: string) => string): { name: string; hint: string } {
  const key = `web.tools.each.${tool}`;
  const name = tr(key);
  if (name !== key) return { name, hint: tr(`${key}.hint`) };
  const [, server, ...rest] = tool.split("__");
  return rest.length ? { name: rest.join("__"), hint: server } : { name: tool, hint: "" };
}
