import type { McpListing, McpServerForm, McpServerRow, PluginRow } from "../../../types";

export type { McpListing };

/** Local ones run a program on this computer; the others are only connected to. */
export const isLocal = (listing: McpListing) => listing.transport === "stdio";

const PLACE = /\{\{(\d+)\}\}/g;
const bareAddress = (url: string) => url.replace(/\/+$/, "").toLowerCase();
const barePackage = (word: string) => word.replace(/(?<=.)(@|==|:)[^/@:=]*$/, "").toLowerCase();

/** What a server is known by, whatever its name here: its address, or its package without the version. */
function identity(listing: McpListing): string {
  if (!isLocal(listing)) return bareAddress(listing.url);
  const word = listing.args.find((group) => group.length === 1 && !group[0].startsWith("-"));
  return word ? barePackage(word[0]) : "";
}

export function sameServer(listing: McpListing, other: McpListing): boolean {
  return identity(listing) !== "" && identity(listing) === identity(other);
}

/** Whether a server is here already: added by the person, or brought by a plugin. */
export function whereItIs(
  listing: McpListing, servers: McpServerRow[], plugins: PluginRow[],
): "added" | "plugin" | null {
  const wanted = identity(listing);
  if (!wanted) return null;
  const words = (text: string) => text.split(/\s+/);
  const has = (values: string[]) => values.some(
    (value) => bareAddress(value) === wanted || barePackage(value) === wanted);
  if (servers.some((server) => has([server.url, ...server.args]))) return "added";
  const brought = plugins.some((plugin) => plugin.enabled && plugin.programs.some((line) => (
    line.startsWith("MCP server ") && has(words(line)))));
  return brought ? "plugin" : null;
}

/** A name that a configuration file can have. */
export function nameFor(listing: McpListing): string {
  const last = listing.id.split("/").at(-1) ?? "";
  return last.replace(/[^A-Za-z0-9_.-]+/g, "-").replace(/^-+|-+$/g, "").slice(0, 64);
}

/** The server with the answers filled in. What needs an answer that was left empty is left out. */
export function formFor(listing: McpListing, answers: string[]): McpServerForm {
  const places = (text: string) => [...text.matchAll(PLACE)].map((match) => Number(match[1]));
  const complete = (text: string) => places(text).every((index) => answers[index]?.trim());
  const fill = (text: string) => text.replace(PLACE, (_, index: string) => (answers[Number(index)] ?? "").trim());
  const record = (values: Record<string, string>) => Object.fromEntries(
    Object.entries(values).filter(([, value]) => complete(value)).map(([key, value]) => [key, fill(value)]));
  const named = isLocal(listing) ? listing.env : listing.headers;
  const secret = Object.keys(named).filter((key) => (
    complete(named[key]) && places(named[key]).some((index) => listing.inputs[index]?.secret)));
  const common = { scope: "user" as const, transport: listing.transport, secret };
  if (!isLocal(listing)) return { ...common, url: fill(listing.url), headers: record(listing.headers) };
  const args = listing.args.filter((group) => group.every(complete)).flat().map(fill);
  return { ...common, command: listing.command, args, env: record(listing.env) };
}

/** Whether the answer goes into a header or a variable; only those can be kept out of the file. */
export function isKept(listing: McpListing, index: number): boolean {
  const named = isLocal(listing) ? listing.env : listing.headers;
  return listing.inputs[index].secret && Object.values(named).some((value) => value.includes(`{{${index}}}`));
}
