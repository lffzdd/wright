const SHOW_KEYS = "wright.settings.showKeys";

export function readShowKeys(): boolean {
  try { return localStorage.getItem(SHOW_KEYS) === "1"; } catch { return false; }
}

export function writeShowKeys(value: boolean) {
  try { localStorage.setItem(SHOW_KEYS, value ? "1" : "0"); } catch { /* per-viewer convenience only */ }
}
