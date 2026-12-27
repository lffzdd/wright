const CJK = /[\u3041-\u30ff\u3400-\u4dbf\u4e00-\u9fff\uac00-\ud7af\uf900-\ufaff]/;

/** The words of a question to mark: whole words, and pairs of Chinese characters, as the index has them. */
function wordsOf(query: string): string[] {
  const words = new Set<string>();
  for (const run of query.toLowerCase().match(/[\u3041-\u30ff\u3400-\u4dbf\u4e00-\u9fff\uac00-\ud7af\uf900-\ufaff]+|[\p{L}\p{N}]+/gu) ?? []) {
    if (!CJK.test(run)) words.add(run);
    else if (run.length === 1) words.add(run);
    else for (let index = 0; index < run.length - 1; index += 1) words.add(run.slice(index, index + 2));
  }
  return [...words].filter((word) => word.length > 1 || CJK.test(word));
}

/** The text in pieces, with those that the question asked for marked. */
export function splitMatches(text: string, query: string): Array<{ text: string; match: boolean }> {
  const lower = text.toLowerCase();
  // Lowercasing changes the length of a few letters; positions would be off then.
  if (lower.length !== text.length) return [{ text, match: false }];
  const marked = new Array<boolean>(text.length).fill(false);
  for (const word of wordsOf(query)) {
    for (let at = lower.indexOf(word); at >= 0; at = lower.indexOf(word, at + 1)) {
      const inside = !CJK.test(word) && /[\p{L}\p{N}]/u.test(lower[at - 1] ?? "");
      if (!inside) marked.fill(true, at, at + word.length);
    }
  }
  const pieces: Array<{ text: string; match: boolean }> = [];
  for (let index = 0; index < text.length; index += 1) {
    const last = pieces.at(-1);
    if (last && last.match === marked[index]) last.text += text[index];
    else pieces.push({ text: text[index], match: marked[index] });
  }
  return pieces;
}
