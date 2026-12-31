import { toolGroups, type GroupSettings } from "../settings/blocks/ToolGroups";
import { toolsSection } from "../settings/blocks/setup";
import { present, type Entry, type SectionContext } from "../settings/entries";
import { TextSetting } from "../settings/fields";
import { SecretRow } from "../settings/SecretField";
import { UserBrowserCard } from "../settings/UserBrowserCard";

/** What the tools read and write; the settings have more. */
export type ToolsContext = Pick<
  SectionContext, "tr" | "projectId" | "runtime" | "run" | "row" | "secrets" | "permissions" | "blocks">;

/** The settings that belong to a group of tools. */
export function toolSettings(ctx: ToolsContext): GroupSettings {
  const { tr } = ctx;
  const timeoutItem = ctx.runtime.item("tools.shell_timeout");
  return {
    shell: present([
      timeoutItem && ctx.row("tools.shell_timeout", {
        control: (props) => <TextSetting item={timeoutItem} {...props} suffix={tr("web.settings.unit_seconds")} />,
      }),
      ctx.row("tools.shell_output"),
    ]),
    edit: present([ctx.row("tools.check_edits")]),
    web: present([
      ctx.row("tools.web_search"),
      ...["TAVILY_API_KEY", "BRAVE_API_KEY"].map((name): Entry => ({
        id: name, terms: `${name} ${tr("web.tools.search_key")}`,
        node: <SecretRow name={name} hint={tr(`web.tools.key.${name}`)} secrets={ctx.secrets} />,
      })),
    ]),
    browser: [{ id: "user-browser", terms: `${tr("web.browser.title")} browser extension`,
      node: <UserBrowserCard run={ctx.run} permissions={ctx.permissions} /> }],
  };
}

export const isBuiltin = (id: string) => toolsSection(id) === "tools";

/** The tools that come with Wright, block by block, each with the settings that belong to it. */
export function BuiltinTools({ ctx, unfold }: { ctx: ToolsContext; unfold?: string }) {
  return toolGroups(ctx, isBuiltin, toolSettings(ctx), unfold);
}
