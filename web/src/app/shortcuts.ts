export const DEFAULT_SHORTCUTS = {
  settings: "Mod+Comma",
  palette: "Mod+KeyK",
  newSession: "Alt+KeyN",
  sidebar: "Mod+KeyB",
  inspector: "Mod+KeyJ",
  terminal: "Mod+Backquote",
} as const;
export type Shortcut = keyof typeof DEFAULT_SHORTCUTS;

export function readShortcuts(value: unknown): Partial<Record<Shortcut, string>> {
  const entries = Array.isArray(value) ? value : [];
  return Object.fromEntries(entries.flatMap((entry) => {
    if (typeof entry !== "string") return [];
    const [action, keys] = entry.split("=");
    if (!Object.hasOwn(DEFAULT_SHORTCUTS, action) || !isShortcut(keys)) return [];
    return [[action, keys]];
  }));
}

function isShortcut(value: string | undefined): boolean {
  return Boolean(value && /^(Mod\+|Alt\+|Control\+)(Alt\+|Control\+)?(Shift\+)?(Key[A-Z]|Digit[0-9]|Comma|Period|Backquote)$/.test(value));
}

export function keyCombination(event: Pick<KeyboardEvent, "metaKey" | "ctrlKey" | "altKey" | "shiftKey" | "code" | "key">): string {
  const mac = /Mac/i.test(navigator.platform);
  const mod = event.metaKey || (!mac && event.ctrlKey);
  const mods = [mod && "Mod", event.altKey && "Alt", mac && event.ctrlKey && "Control", event.shiftKey && "Shift"];
  const named = { ",": "Comma", ".": "Period", "`": "Backquote" }[event.key];
  const letter = /^[a-z]$/i.test(event.key) ? `Key${event.key.toUpperCase()}` : event.key;
  return [...mods.filter(Boolean), event.code || named || letter].join("+");
}

export function recordable(value: string): boolean {
  return isShortcut(value) && !["Mod+Period", "Alt+Enter"].includes(value);
}

export function shortcutKeycaps(binding: string): string[] {
  const mac = /Mac/i.test(navigator.platform);
  const labels: Record<string, string> = {
    Mod: mac ? "⌘" : "Ctrl", Alt: mac ? "⌥" : "Alt", Control: mac ? "⌃" : "Ctrl",
    Shift: mac ? "⇧" : "Shift", Comma: ",", Period: ".", Backquote: "`",
  };
  return binding.split("+").map((key) => labels[key] ?? key.replace(/^(Key|Digit)/, ""));
}
