const LATIN = /[A-Za-z0-9]/;

/** Puts what was said at the cursor, with a space where two words would run together. */
export function insertSpoken(value: string, from: number, to: number, said: string): { value: string; caret: number } {
  const before = value.slice(0, from);
  const after = value.slice(to);
  const last = before.at(-1) ?? "";
  const apart = LATIN.test(said[0] ?? "") && /[A-Za-z0-9.,;:!?)]/.test(last) ? " " : "";
  const next = LATIN.test(after[0] ?? "") && /[A-Za-z0-9.,;:!?]/.test(said.at(-1) ?? "") ? " " : "";
  const start = `${before}${apart}${said}${next}`;
  return { value: start + after, caret: start.length };
}
