/**
 * What an agent proposes to change in its own instructions.
 * Without `old` it adds a line, without `new` it takes one out.
 */
export type InstructionChange = { old: string; new: string; work: string };

const once = (text: string, part: string) => Boolean(part) && text.split(part).length === 2;

/** The line as it stands among the others: a list goes on as a list. */
function asLine(text: string, line: string): string {
  const last = text.trimEnd().split("\n").at(-1) ?? "";
  return last.startsWith("- ") && !line.startsWith("- ") ? `- ${line}` : line;
}

/** Without the part, and without its line when nothing else is on it. */
function without(text: string, part: string): string {
  const at = text.indexOf(part);
  const after = at + part.length;
  const start = at === 0 ? 0 : text.lastIndexOf("\n", at - 1) + 1;
  const end = text.indexOf("\n", after) < 0 ? text.length : text.indexOf("\n", after);
  if (!/^\s*-?\s*$/.test(text.slice(start, at) + text.slice(after, end))) {
    return text.slice(0, at) + text.slice(after);
  }
  return end < text.length ? text.slice(0, start) + text.slice(end + 1) : text.slice(0, Math.max(0, start - 1));
}

/** The instructions with the change, or null when they are no longer those it was made for. */
export function changed(text: string, change: InstructionChange): string | null {
  if (!change.old) {
    if (!change.new || text.includes(change.new)) return null;
    return text.trim() ? `${text.trimEnd()}\n${asLine(text, change.new)}` : change.new;
  }
  // The new text may hold the old one, which is then still there after the change.
  const done = change.new.includes(change.old) && text.includes(change.new);
  if (done || !once(text, change.old)) return null;
  // A function, since a "$" in the text means nothing special.
  return change.new ? text.replace(change.old, () => change.new) : without(text, change.old);
}

/** The instructions as they were before, or null when the change is not in them. */
export function unchanged(text: string, change: InstructionChange): string | null {
  if (!change.new) return text.includes(change.old) ? null : changed(text, { ...change, old: "", new: change.old });
  // Where the old text still stands, this is not the change that was made.
  const still = change.old && text.includes(change.old) && !change.new.includes(change.old);
  if (still || !once(text, change.new)) return null;
  return change.old ? text.replace(change.new, () => change.old) : without(text, change.new);
}

/** The lines that differ, as a patch. Instructions are short, so every pair of lines can be compared. */
export function changedLines(before: string, after: string): string {
  const [old, now] = [before.split("\n"), after.split("\n")];
  // How many lines the two still have in common from here on.
  const same = Array.from({ length: old.length + 1 }, () => new Array<number>(now.length + 1).fill(0));
  for (let a = old.length - 1; a >= 0; a--) {
    for (let b = now.length - 1; b >= 0; b--) {
      same[a][b] = old[a] === now[b] ? same[a + 1][b + 1] + 1 : Math.max(same[a + 1][b], same[a][b + 1]);
    }
  }
  const lines: string[] = [];
  const mark = (sign: string, line: string) => { if (line.trim()) lines.push(sign + line); };
  let [a, b] = [0, 0];
  while (a < old.length || b < now.length) {
    if (a < old.length && b < now.length && old[a] === now[b]) { a++; b++; }
    else if (a < old.length && (b === now.length || same[a + 1][b] >= same[a][b + 1])) mark("-", old[a++]);
    else mark("+", now[b++]);
  }
  return lines.join("\n");
}
