import { present, t } from "../../i18n";
import type { Interaction } from "../../types";
import { commandRuleDetails, commandRuleLabel, networkRuleLabel, programName } from "./permission-resource";

export type Choice = NonNullable<Interaction["choices"]>[number];
export type Action = "image" | "shell" | "network" | "http" | "file_write" | "file_read" | "tool";

/** Reasons that only restate "this needs approval" add nothing to the card. */
const GENERIC_REASONS = new Set(["permission.needs_approval", "", "permission.publish"]);
/** Flags already implied by the action sentence. */
export const IMPLIED_FLAGS = new Set(["saves_memory", "reads_files", "writes_files", "executes_shell", "network_read", "memory_egress", "chosen_provider"]);

export function actionOf(interaction: Interaction): Action {
  const tool = interaction.tool_name || "";
  const operation = interaction.operation || "";
  // A running sandboxed command asks to reach a host through the egress proxy.
  if (operation === "network_connect") return "network";
  if (tool === "generate_image") return "image";
  if (tool === "shell" || tool === "execute_command") return "shell";
  if (interaction.http_target || tool === "http_request") return "http";
  if (operation.includes("file_write") || ["write", "edit", "notebook_edit", "write_file", "edit_file"].includes(tool)) return "file_write";
  if (operation.includes("file_read") || ["read", "grep", "code_lookup", "glob", "ls", "read_file", "list_directory"].includes(tool)) return "file_read";
  return "tool";
}

/** A website in the browser the user works in, signed in as them. */
export const USER_SITE = "permission.user_site";

export function targetOf(interaction: Interaction, action: Action): string {
  if (action === "shell") return interaction.command || interaction.subject || "";
  // What it draws, then where the description goes and what is read and saved.
  if (action === "image") return [...new Set([interaction.subject, ...(interaction.targets ?? [])])].filter(Boolean).join("\n");
  if (action === "network") return interaction.subject || "";
  if (interaction.reason_code === USER_SITE) return interaction.http_target || interaction.subject || "";
  if (action === "http" && interaction.http_target) return `${interaction.http_method || "GET"} ${interaction.http_target}`;
  if (interaction.targets?.length) return [...new Set(interaction.targets)].join("\n");
  return interaction.subject || interaction.tool_name || "";
}

/** Show paths inside the project relative to it; keep everything else whole. */
export function displayPath(path: string, root?: string): string {
  if (!root || !path) return path;
  const base = root.replace(/[\\/]+$/, "");
  if (path === base) return ".";
  if (path.startsWith(`${base}/`) || path.startsWith(`${base}\\`)) return path.slice(base.length + 1);
  return path;
}

function operationsLabel(choice: Choice): string {
  const ops = choice.operations ?? [];
  if (ops.includes("file_write")) return t("web.approval.ops_write");
  if (ops.includes("file_read")) return t("web.approval.ops_read");
  return "";
}

/** host:port, with an IPv6 host in brackets; the bare host when there is no port. */
function hostAuthority(host: string, port: number) {
  if (!port) return host;
  return host.includes(":") ? `[${host}]:${port}` : `${host}:${port}`;
}

/** Edits anywhere in the project. */
function isAllEdits(choice: Choice): boolean {
  return Boolean(choice.whole_project && choice.operations?.includes("file_write"));
}

/** A rule longer than this gets a line of its own. */
export const LONG_RULE = 56;

/**
 * The rule on its quick button. The card shows the file's full path right above,
 * so one far away on the disk goes by its name here and the button stays short.
 */
export function quickLabel(choice: Choice, root?: string): string {
  const text = describeChoice(choice, root);
  if (choice.resource_kind !== "file" || text.length <= LONG_RULE) return text;
  return describeChoice({ ...choice, scope: choice.scope.split(/[\\/]/).pop() || choice.scope }, root);
}

/** One readable line for a remembered rule: what, where, and for how long. */
export function describeChoice(choice: Choice, root?: string): string {
  const kind = choice.resource_kind;
  const lifetime = t(`web.approval.lifetime.${choice.lifetime || "session"}`);
  if (isAllEdits(choice) && (choice.lifetime === "session" || choice.lifetime === "project")) {
    return t(`web.approval.rule_all_edits.${choice.lifetime}`);
  }
  if (kind === "directory") {
    return t("web.approval.rule_directory", { ops: operationsLabel(choice), path: `${displayPath(choice.scope, root)}/`, lifetime });
  }
  if (kind === "file") {
    return t("web.approval.rule_file", { ops: operationsLabel(choice), path: displayPath(choice.scope, root), lifetime });
  }
  if (kind === "shell") {
    const [command] = choice.scope.split(" · ");
    // The card shows the whole command above; a script again in the button would crowd out the reason.
    if (choice.scope.length > LONG_RULE || choice.scope.includes("\n")) return t("web.approval.rule_same_command", { lifetime });
    return t("web.approval.rule_shell", { command: command || choice.scope, lifetime });
  }
  if (kind === "command") {
    // The program's name reads better than its full path; the path stays in the button's tooltip.
    const resource = choice.resource ?? {};
    const argv = resource.argv ?? [];
    const short = argv.length ? { ...resource, argv: [programName(argv[0]), ...argv.slice(1)] } : resource;
    return `${commandRuleLabel(short, choice.scope)} · ${lifetime}`;
  }
  if (kind === "sandbox_network") {
    return t("web.approval.rule_sandbox_network", { lifetime });
  }
  if (kind === "network_host") {
    const resource = choice.resource ?? {};
    const host = String(resource.host ?? choice.scope);
    const port = Number(resource.port ?? 0);
    return t("web.approval.rule_network_host", { host: hostAuthority(host, port), lifetime });
  }
  if (kind === "network") {
    // Scope from older prompts includes the method; structured resources keep
    // that method separate from the URL so authority is readable at a glance.
    const target = choice.scope.replace(/^[A-Z]+(?:, [A-Z]+)* /, "");
    return `${networkRuleLabel(choice.resource ?? {}, target)} · ${lifetime}`;
  }
  if (kind === "website") return t("web.approval.rule_website", { site: choice.scope, lifetime });
  if (kind === "publication") {
    return t(choice.resource?.tool_name === "git_push" ? "web.approval.rule_push" : "web.approval.rule_pull_request", { lifetime });
  }
  const server = kind === "tool" ? /^mcp__(.+)__\*$/.exec(choice.resource?.tool_name || "") : null;
  if (server) return t("web.approval.rule_mcp_server", { server: server[1], lifetime });
  if (kind === "tool") return t("web.approval.rule_tool", { tool: choice.resource?.tool_name || choice.scope, lifetime });
  return `${choice.label} · ${lifetime}`;
}

/**
 * The one remembered rule worth a button of its own: session-scoped, and for a
 * file inside the project all edits there, so the next folder does not ask again.
 */
export function quickChoice(choices: Choice[], outsideScope: boolean, network = false): Choice | undefined {
  const session = choices.filter((choice) => choice.lifetime === "session");
  const host = session.find((choice) => choice.resource_kind === "network_host");
  if (host) return host;
  if (network) {
    return session.find((choice) => choice.resource_kind === "sandbox_network");
  }
  const prefix = session.find((choice) => choice.resource_kind === "command" && choice.resource?.command_match === "argv_prefix");
  if (prefix) return prefix;
  const executable = session.find((choice) => choice.resource_kind === "command" && choice.resource?.command_match === "executable");
  if (executable) return executable;
  const origin = session.find((choice) => choice.resource_kind === "network" && choice.resource?.path_match !== "exact");
  if (origin) return origin;
  if (!outsideScope) {
    const folder = session.find(isAllEdits)
      ?? session.find((choice) => choice.resource_kind === "directory" && choice.operations?.includes("file_write"))
      ?? session.find((choice) => choice.resource_kind === "directory");
    if (folder) return folder;
  }
  return session.find((choice) => choice.resource_kind === "file" && !choice.operations?.includes("file_write"))
    ?? session.find((choice) => choice.resource_kind === "file")
    ?? session[0];
}

export function directoryGroup(choice: Choice): string {
  if (choice.resource_kind !== "directory") return "";
  return `${choice.lifetime || "session"}:${choice.operations?.includes("file_write") ? "write" : "read"}`;
}

/** Directory choices by lifetime and access, in the server's nearest-first order. */
export function directoryLevels(choices: Choice[]): Record<string, Choice[]> {
  const groups: Record<string, Choice[]> = {};
  for (const choice of choices) {
    const key = directoryGroup(choice);
    if (key) (groups[key] ??= []).push(choice);
  }
  return groups;
}

const LIFETIME_ORDER: Record<string, number> = { session: 0, project: 1, user: 2 };
const KIND_ORDER: Record<string, number> = {
  file: 0, directory: 1, shell: 3, command: 4, network: 5, tool: 6, sandbox_network: 7,
};

/** Narrow and short-lived first: the list reads from least to most authority. */
export function rank(choice: Choice): number {
  const lifetime = LIFETIME_ORDER[choice.lifetime || "session"] ?? 3;
  const kind = KIND_ORDER[choice.resource_kind || ""] ?? 4;
  const writes = choice.operations?.includes("file_write") ? 1 : 0;
  return lifetime * 100 + kind * 10 + writes;
}

export function sentence(text: string): string {
  return text ? text.charAt(0).toUpperCase() + text.slice(1) : text;
}

/**
 * Number keys answer the card only after it has been up this long, so a digit
 * typed in the composer just as the card takes focus cannot approve anything.
 */
export const DIGIT_ARM_MS = 600;

export function isMac(): boolean {
  return typeof navigator !== "undefined" && /Mac/i.test(navigator.platform);
}

/** Why the card asks, when that adds to the action sentence and the badges. */
export function approvalReason(interaction: Interaction, risks: string[], outsideScope: boolean): string {
  if (risks.includes("recursive_delete")) return t("web.scope_note.recursive_delete");
  const code = interaction.reason_code || "";
  // The "outside this project" badge already says what outside_scope would.
  if (GENERIC_REASONS.has(code) || (outsideScope && code === "permission.outside_scope")) return "";
  return present(code, interaction.reason_params, interaction.reason ?? "");
}

/** What the quick rule covers beyond its label: a command's boundary or a directory's depth. */
export function quickRuleDetails(quick: Choice | undefined, host: boolean): string {
  if (quick?.resource_kind === "command") {
    const boundary = t(host ? "web.approval.host_command_boundary" : "web.approval.command_boundary");
    return [commandRuleDetails(quick.resource ?? {}), boundary].filter(Boolean).join(" ");
  }
  return quick?.resource_kind === "directory" && !isAllEdits(quick) ? t("web.approval.directory_recursive") : "";
}

/** The answer a failed send kept, named the way its button was. */
export function keptChoiceLabel(choiceId: string, choices: Choice[], root?: string): string {
  if (choiceId === "deny") return t("permission.choice.deny");
  if (choiceId === "allow_once") return t("web.allow_once");
  const tasks = choices.find((item) => item.id === choiceId)?.resource?.tasks;
  if (tasks) return t("web.approval.allow_batch", { count: tasks.length });
  const choice = choices.find((item) => item.id === choiceId) ?? { id: choiceId, label: choiceId, scope: "", persistence: "" };
  return describeChoice(choice, root);
}

/** Remote git operations; other git subcommands stay local. */
const GIT_REMOTE = /(^|[\s;&|(])git\s+(clone|fetch|pull|push|ls-remote|submodule)\b/;
const NETWORK_PROGRAMS = /(^|[\s;&|(])(ssh|scp|sftp|rsync|ping|nc|telnet|ftp|gh)\b/;

/**
 * Whether a shell command looks like it reaches the network, so the card puts
 * "also allow network" next to the buttons. Other commands keep it under More options.
 */
export function mayNeedNetwork(interaction: Interaction): boolean {
  const flags = interaction.risk_flags ?? [];
  if (flags.includes("network_fetch") || flags.includes("package_manager")) return true;
  const command = interaction.command || interaction.subject || "";
  return GIT_REMOTE.test(command) || NETWORK_PROGRAMS.test(command);
}
