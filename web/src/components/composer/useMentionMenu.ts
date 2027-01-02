import { use, useEffect, useRef, useState } from "react";
import { api } from "../../api";
import { WorksContext } from "../../app/useWorks";
import { useT } from "../../i18n";
import type { FileReference, McpServerView, Work } from "../../types";
import { sessionTitle } from "../session/session";
import { mentionRows } from "./mentionSources";

export type MentionItem = {
  id: string;
  label: string;
  hint?: string;
  insert: string;
  reference?: FileReference;
  /** What stands between the brackets of `@[…]`. */
  token?: string;
  /** Under which heading it stands, once there is more than files. */
  group?: "preset" | "conversation" | "file";
  work?: Work;
};

export type MentionMenu = { kind: "file" | "command"; query: string; index: number };

/** Right after a Chinese word or another name too, where nobody types a space; not in an address, and not a name
    that is complete. */
export const MENTION = /(^|\s|[\]\u3000-\u9fff\uff00-\uffef](?=@))([@/])(?!\[[^\]]*\])([^\s]*)$/;

function scrollSelectedOption(listbox: HTMLDivElement | null) {
  const selected = listbox?.querySelector<HTMLElement>(".pop-i.sel");
  if (typeof selected?.scrollIntoView === "function") {
    selected.scrollIntoView({ block: "nearest", inline: "nearest" });
  }
}

/** Wright's commands, the skills in use and the prompts of MCP servers; a command wins over a skill of its name. */
async function loadCommands(projectId: string | null, prompts: { name: string; description: string }[]) {
  const [commands, switches] = await Promise.all([
    api.commands(),
    // The commands still work when the skill list cannot be read.
    api.skillSwitches(projectId).catch(() => ({ skills: [] })),
  ]);
  const taken = new Set(commands.map((command) => command.name));
  const skills = switches.skills
    .filter((skill) => skill.enabled && !taken.has(`/${skill.id}`))
    .map((skill) => ({ name: `/${skill.id}`, description: skill.description }));
  return [...commands, ...skills, ...prompts];
}

/** Loom-style @ / mention list: fetch when the active token changes, render only when results are ready. */
export function useMentionMenu(sessionId: string, projectId?: string | null, servers?: McpServerView[]) {
  // Read once each time the menu opens, not for every letter: Enter must not meet a list that is still loading.
  const commandsRef = useRef<ReturnType<typeof loadCommands> | null>(null);
  const promptsRef = useRef<{ name: string; description: string }[]>([]);
  promptsRef.current = (servers ?? []).flatMap((server) => (server.prompts ?? []).map((prompt) => ({
    name: prompt.command,
    description: [prompt.arguments.map((item) => item.required ? item.name : `[${item.name}]`).join(" "), prompt.description || server.name]
      .filter(Boolean).join(" · "),
  })));
  const [menu, setMenu] = useState<MentionMenu | null>(null);
  const [results, setResults] = useState<MentionItem[]>([]);
  const [menuError, setMenuError] = useState("");
  const [menuLoading, setMenuLoading] = useState(false);
  const listRef = useRef<HTMLDivElement>(null);
  const tr = useT();
  const inside = use(WorksContext);
  const sources = useRef(inside?.mentions);
  // Beside a conversation there is nobody to hand work to.
  sources.current = sessionId.includes("-side-") ? undefined : inside?.mentions;
  const title = useRef(tr);
  title.current = tr;

  const menuKind = menu?.kind;
  const menuQuery = menu?.query;
  const menuIndex = menu?.index;

  const close = () => setMenu(null);

  const refresh = (value: string, caret: number) => {
    const match = MENTION.exec(value.slice(0, caret));
    if (!match) { close(); return; }
    setMenu({ kind: match[2] === "@" ? "file" : "command", query: match[3], index: 0 });
  };

  const openFile = () => setMenu({ kind: "file", query: "", index: 0 });

  const step = (direction: 1 | -1) => {
    setMenu((current) => {
      if (!current || !results.length) return current;
      const next = (current.index + direction + results.length) % results.length;
      return next === current.index ? current : { ...current, index: next };
    });
  };

  useEffect(() => { if (menuKind !== "command") commandsRef.current = null; }, [menuKind, projectId]);

  useEffect(() => {
    if (menuKind === undefined || menuQuery === undefined) return;
    let cancelled = false;
    setResults([]);
    setMenuError("");
    setMenuLoading(true);
    const load = menuKind === "command"
      ? (commandsRef.current ??= loadCommands(projectId ?? null, promptsRef.current)).then((commands) => commands
        .filter((command) => command.name.toLowerCase().includes(menuQuery.toLowerCase()))
        .map((command) => ({
          id: command.name, label: command.name, hint: command.description, insert: command.name,
        })))
      : (projectId ? api.references(projectId, menuQuery) : api.search(sessionId, menuQuery, "file"))
        .then((found) => {
          const rows = "results" in found ? found.results : [];
          const named = sources.current && mentionRows(sources.current, menuQuery, {
            sessionId, projectId, titleOf: (session) => sessionTitle(session, title.current),
          });
          const others: MentionItem[] = named ? [...named.presets, ...named.conversations].map((row) => ({ ...row, insert: "" })) : [];
          return [...others, ...rows.map((item): MentionItem => ({
            id: String(item.path),
            group: "file",
            label: String(item.path),
            insert: "",
            reference: {
              kind: "file" as const,
              path: String(item.path),
              name: String(item.name ?? item.path),
              project_id: String(item.project_id ?? projectId ?? ""),
              external: Boolean(item.external),
            },
          }))];
        });
    load.then((items) => {
      if (cancelled) return;
      if (!items.length) { setMenuLoading(false); setMenu(null); return; }
      setResults(items);
      setMenuLoading(false);
    }).catch((error) => {
      commandsRef.current = null;
      if (!cancelled) { setMenuError(String(error)); setMenuLoading(false); }
    });
    return () => { cancelled = true; };
  }, [menuKind, menuQuery, sessionId, projectId]);

  useEffect(() => {
    if (menuLoading || menuIndex === undefined) return;
    scrollSelectedOption(listRef.current);
  }, [menuIndex, menuLoading]);

  const open = Boolean(menu && (menuError || (!menuLoading && results.length > 0)));

  return {
    menu, results, menuError, menuLoading, listRef, open, close, refresh, openFile, step,
  };
}