import { t } from "../../i18n";
import type { PermissionResource } from "../../types";

/** Quotes retain visible argument boundaries; this is a description, not executable shell. */
export function commandArguments(argv: string[]): string {
  return argv.map((arg) => /^[\w./:-]+$/.test(arg) ? arg : JSON.stringify(arg)).join(" ");
}

export function commandRuleLabel(resource: PermissionResource, fallback: string): string {
  const argv = resource.argv ?? [];
  if (resource.programs?.length) return t("web.grant_line.executable", { program: resource.programs.join(", ") });
  if (resource.command_match === "executable") return t("web.grant_line.executable", { program: argv[0] || fallback });
  return t("web.grant_line.argv_prefix", { prefix: argv.length ? commandArguments(argv) : fallback });
}

/** Programs that run code they are given, so "any arguments" also means "any code". */
const RUNS_CODE = new Set([
  "bash", "sh", "zsh", "fish", "dash", "ksh", "pwsh", "powershell", "cmd", "env", "xargs", "sudo", "find",
  "python", "python3", "node", "deno", "bun", "ruby", "perl", "php", "lua", "java", "osascript",
  "npm", "npx", "pnpm", "yarn", "make", "cargo", "go", "uv", "uvx", "pip", "pip3", "poetry", "gradle", "mvn",
]);

/** The file name of a program path, without a Windows .exe suffix. */
export function programName(path: string): string {
  return (path.split(/[\\/]/).pop() || path).replace(/\.exe$/i, "");
}

/** Whether a program reads its arguments as code to run (interpreters, shells, task runners). */
export function runsCode(path: string): boolean {
  return RUNS_CODE.has(programName(path).toLowerCase().replace(/[\d.]+$/, ""));
}

/** What an "any arguments" or prefix rule covers beyond its label; empty when the label says it all. */
export function commandRuleDetails(resource: PermissionResource): string {
  if (resource.command_match !== "executable") return t("web.approval.prefix_details");
  const programs = resource.programs?.length ? resource.programs : resource.argv ?? [];
  return programs.some(runsCode) ? t("web.approval.executable_details") : "";
}

export function networkRuleLabel(resource: PermissionResource, fallback: string, methods?: string[]): string {
  // Host rules (any tool, no methods) cover Shell egress, web_fetch and http_request alike.
  if (resource.tool_name === "*") {
    return t(resource.allow_private ? "web.grant_line.network_host_private" : "web.grant_line.network_host", { target: fallback });
  }
  return t(resource.path_match === "exact" ? "web.grant_line.network_path" : "web.grant_line.network_origin", {
    target: fallback, methods: (resource.methods ?? methods)?.join(", ") || "GET",
  });
}
