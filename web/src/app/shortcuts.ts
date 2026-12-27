export const DEFAULT_SHORTCUTS = {
  settings: "Mod+Comma",
  palette: "Mod+KeyK",
  newSession: "Alt+KeyN",
  sidebar: "Mod+KeyB",
  inspector: "Mod+KeyJ",
  terminal: "Mod+Backquote",
  aside: "Mod+Semicolon",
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
  return Boolean(value && /^(Mod\+|Alt\+|Control\+)(Alt\+|Control\+)?(Shift\+)?(Key[A-Z]|Digit[0-9]|Comma|Period|Semicolon|Backquote)$/.test(value));
}

export function isMacPlatform(): boolean {
  return typeof navigator !== "undefined" && /Mac|iPhone|iPad|iPod/i.test(navigator.platform);
}

export function keyCombination(event: Pick<KeyboardEvent, "metaKey" | "ctrlKey" | "altKey" | "shiftKey" | "code" | "key">): string {
  const mac = isMacPlatform();
  const mod = event.metaKey || (!mac && event.ctrlKey);
  const mods = [mod && "Mod", event.altKey && "Alt", mac && event.ctrlKey && "Control", event.shiftKey && "Shift"];
  const named = { ",": "Comma", ".": "Period", ";": "Semicolon", "`": "Backquote" }[event.key];
  const letter = /^[a-z]$/i.test(event.key) ? `Key${event.key.toUpperCase()}` : event.key;
  return [...mods.filter(Boolean), event.code || named || letter].join("+");
}

export function recordable(value: string): boolean {
  return isShortcut(value) && !["Mod+Period", "Alt+Enter"].includes(value);
}

export function shortcutKeycaps(binding: string, compactEnter = false): string[] {
  const mac = isMacPlatform();
  const labels: Record<string, string> = {
    Mod: mac ? "⌘" : "Ctrl", Alt: mac ? "⌥" : "Alt", Control: mac ? "⌃" : "Ctrl",
    Shift: mac ? "⇧" : "Shift", Enter: compactEnter ? "↵" : "Enter",
    Comma: ",", Period: ".", Semicolon: ";", Backquote: "`",
  };
  return binding.split("+").map((key) => labels[key] ?? key.replace(/^(Key|Digit)/, ""));
}

/** Formats a shortcut binding cleanly for the current OS (`⌘K` on Mac, `Ctrl+K` elsewhere). */
export function formatShortcut(binding: string, compactEnter = false): string {
  return shortcutKeycaps(binding, compactEnter).join(isMacPlatform() ? "" : "+");
}

/** Resolves a named shortcut using any active user overrides from `ui.shortcuts`. */
export function resolvedShortcut(name: Shortcut, overrides?: Partial<Record<Shortcut, string>>): string {
  return formatShortcut(overrides?.[name] ?? DEFAULT_SHORTCUTS[name]);
}
