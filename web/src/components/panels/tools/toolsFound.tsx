import type { ReactNode } from "react";
import { Icon } from "../../ui/Icon";
import { BlockIcon } from "../settings/blocks/BlockIcon";
import { blocksWithTools } from "../settings/blocks/ToolGroups";
import { toolText } from "../settings/blocks/toolText";
import type { Entry, SectionContext, ToolsTab } from "../settings/entries";
import { aboutInstalled } from "../settings/knownMarkets";
import { isBuiltin, toolSettings } from "./BuiltinTools";

/** What a search in the settings finds among the tools. They are changed on their own page, so each leads there. */
export function toolsFound(ctx: SectionContext): Entry[] {
  const { tr, searching, blocks, mcp, skills, plugins } = ctx;
  if (!searching) return [];
  const entry = (
    tab: ToolsTab, id: string, terms: string, icon: ReactNode, name: string, about: string, group?: string,
  ): Entry => ({
    id: `${tab}-${id}`, terms: `${tr("web.tools")} ${tr(`web.tools.tab.${tab}`)} ${terms}`,
    node: <button type="button" className="work-found" onClick={() => ctx.openSection(tab, group)}>
      {icon}<span><b>{name}</b><small>{about}</small></span><Icon name="external" size={13} /></button>,
  });
  const tile = (id: string, group: string) => <span className="block-tile" data-group={group}>
    <BlockIcon id={id} size={17} /></span>;
  const settings = toolSettings(ctx);
  return [
    ...blocksWithTools(blocks, isBuiltin, settings).map(({ id, group, tools }) => {
      const texts = tools.map((tool) => ({ id: tool.name, ...toolText(tool.name, tr) }));
      const terms = [tr(`web.block.${id}`), ...texts.flatMap((text) => Object.values(text)),
        ...(settings[id] ?? []).map((item) => item.terms)].join(" ");
      return entry("tools", id, terms, tile(id, group),
        tr(`web.block.${id}`), tr(`web.block.${id}.hint`), id);
    }),
    ...(mcp.data?.servers ?? []).map((server) => entry("mcp", `${server.scope}-${server.name}`,
      `${server.name} mcp.json`,
      <span className="mcp-server-icon" aria-hidden="true"><Icon name="plug" size={15} /></span>, server.name,
      tr("web.settings.section.mcp"))),
    ...(skills.data?.skills ?? []).map(({ id, name, description }) => entry("skills", id, `${id} ${name} skills.disabled`,
      tile("skills", "knowledge"), name || id, description)),
    ...(plugins.data?.plugins ?? []).map((plugin) => entry("plugins", plugin.name,
      `${plugin.name} plugin ${plugin.description}`,
      <span className="mcp-server-icon" aria-hidden="true"><Icon name="puzzle" size={15} /></span>, plugin.name,
      aboutInstalled(plugin, tr))),
  ];
}
