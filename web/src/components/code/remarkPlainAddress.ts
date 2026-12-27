import type { Link, Parents, Root } from "mdast";

/** Marks that end a sentence or enclose words in Chinese and Japanese, and that no address holds as it is. */
const ADDRESS_END = /[，。；：！？、（）【】《》〈〉「」『』“”‘’…]/;

/** An address that was typed as plain text, not one between marks that say where it ends. */
function isPlain({ children, position }: Link): boolean {
  const [text] = children;
  if (children.length !== 1 || text.type !== "text" || !position) return false;
  return (position.end.offset ?? 0) - (position.start.offset ?? 0) === text.value.length;
}

function shorten(parent: Parents) {
  for (let index = parent.children.length - 1; index >= 0; index -= 1) {
    const node = parent.children[index];
    if (node.type === "link" && isPlain(node)) {
      const [text] = node.children;
      const end = text.type === "text" ? text.value.search(ADDRESS_END) : -1;
      if (text.type !== "text" || end < 0) continue;
      const rest = text.value.slice(end);
      node.url = node.url.slice(0, node.url.length - rest.length);
      text.value = text.value.slice(0, end);
      parent.children.splice(index + 1, 0, { type: "text", value: rest });
    } else if ("children" in node) shorten(node);
  }
}

/**
 * Ends a plain address at Chinese punctuation: `打开 http://localhost:3000，然后登录`.
 * Markdown lets it go on until the next space, which such a sentence does not have.
 */
export function remarkPlainAddress() {
  return (tree: Root) => shorten(tree);
}
