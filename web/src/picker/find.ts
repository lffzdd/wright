import type { Box } from "./protocol";

/** The element at a point, also inside open shadow roots, without what `ours` covers it with. */
export function elementAt(x: number, y: number, ours: Element): Element | null {
  let found = document.elementsFromPoint(x, y).find((item) => item !== ours) ?? null;
  while (found?.shadowRoot) {
    const inner: Element | undefined = found.shadowRoot.elementsFromPoint(x, y)
      .find((item) => item.getRootNode() === found?.shadowRoot);
    if (!inner) break;
    found = inner;
  }
  return found;
}

/** The room an element's content takes: a heading is as wide as its column, and its words are not. */
function contentBox(element: Element): DOMRect {
  const range = document.createRange();
  range.selectNodeContents(element);
  const box = range.getBoundingClientRect();
  return box.width > 0 && box.height > 0 ? box : element.getBoundingClientRect();
}

const contains = (outer: Box, { left, top, right, bottom }: DOMRect) => (
  left >= outer.x && top >= outer.y && right <= outer.x + outer.width && bottom <= outer.y + outer.height);

/** The outermost elements that lie inside a rectangle; without any, the one it was drawn in. */
export function elementsIn(area: Box, ours: Element): Element[] {
  const inside: Element[] = [];
  const look = (parent: Element) => {
    for (const child of parent.children) {
      const box = contentBox(child);
      if (child === ours) continue;
      if (box.width > 0 && box.height > 0 && contains(area, box)) inside.push(child);
      else look(child);
      if (inside.length >= 8) return;
    }
  };
  look(document.body);
  const middle = elementAt(area.x + area.width / 2, area.y + area.height / 2, ours);
  return inside.length || !middle ? inside : [middle];
}

/** Scrolls what lies under the pointer, as the layer above the page takes its wheel. */
export function scrollAt(event: WheelEvent, ours: Element) {
  const unit = event.deltaMode === WheelEvent.DOM_DELTA_LINE ? 16 : 1;
  const [left, top] = [event.deltaX * unit, event.deltaY * unit];
  for (let node = elementAt(event.clientX, event.clientY, ours); node; node = node.parentElement) {
    const { overflowX, overflowY } = getComputedStyle(node);
    const vertical = /auto|scroll/.test(overflowY) && node.scrollHeight > node.clientHeight;
    const horizontal = /auto|scroll/.test(overflowX) && node.scrollWidth > node.clientWidth;
    if (!vertical && !horizontal) continue;
    const before = [node.scrollLeft, node.scrollTop];
    node.scrollBy({ left, top, behavior: "instant" });
    if (node.scrollLeft !== before[0] || node.scrollTop !== before[1]) return;
  }
  window.scrollBy({ left, top, behavior: "instant" });
}
