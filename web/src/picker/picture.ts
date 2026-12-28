import { domToForeignObjectSvg } from "modern-screenshot";
import type { Box, Drawing } from "./protocol";

/** Room around what was picked, so that the picture shows where it stands. */
const MARGIN = 80;
const LARGEST = 1_400;
/** Drawing the page again takes time for each of its elements. */
const ELEMENTS = 3_000;
const SECONDS = 8;

const clamp = (value: number, low: number, high: number) => Math.min(Math.max(value, low), high);

function cropOf(box: Box): Box {
  const x = clamp(box.x - MARGIN, 0, innerWidth);
  const y = clamp(box.y - MARGIN, 0, innerHeight);
  const right = clamp(box.x + box.width + MARGIN, 0, innerWidth);
  const bottom = clamp(box.y + box.height + MARGIN, 0, innerHeight);
  return { x, y, width: Math.min(right - x, LARGEST), height: Math.min(bottom - y, LARGEST) };
}

/** The largest part of the page around the element that is not too much to draw. */
function rootFor(element: Element): Element {
  const above: Element[] = [];
  for (let node: Element | null = element; node; node = node.parentElement) {
    // The parts of a drawing are nothing without the page's element that holds it.
    if (node instanceof HTMLElement) above.unshift(node);
  }
  return above.find((node) => node.getElementsByTagName("*").length <= ELEMENTS) ?? above.at(-1) ?? element;
}

function backgroundOf(element: Element): string {
  for (let node: Element | null = element; node; node = node.parentElement) {
    const { backgroundColor } = getComputedStyle(node);
    if (!/^(transparent|rgba\(.*, 0\))$/.test(backgroundColor)) return backgroundColor;
  }
  return "#ffffff";
}

/**
 * The page around what was picked, with an outline at it, as the text of an SVG. It is made of the page's elements,
 * as a page may not take a picture of itself. The console turns it into a picture: a page's own policy can forbid that.
 */
export async function drawingOf(element: Element, boxes: Box[], around: Box, ours: Element): Promise<Drawing | null> {
  const crop = cropOf(around);
  if (crop.width < 1 || crop.height < 1) return null;
  const root = rootFor(element);
  const rect = root.getBoundingClientRect();
  // The scrolling of the page itself is drawn like that of any other element.
  const [left, top] = root === document.documentElement ? [0, 0] : [rect.left, rect.top];
  const draw = (fonts: object) => domToForeignObjectSvg(root, {
    ...fonts,
    width: crop.width, height: crop.height, backgroundColor: backgroundOf(root), timeout: SECONDS * 1_000 / 2,
    filter: (node) => node !== ours,
    features: { restoreScrollPosition: true },
    style: {
      width: `${rect.width}px`, height: `${rect.height}px`, margin: "0", transformOrigin: "0 0",
      transform: `translate(${left - crop.x}px, ${top - crop.y}px)`,
    },
  });
  // Reading the page's fonts takes a style sheet of ours, which a strict policy of the page forbids.
  const drawn = draw({}).catch(() => draw({ font: false }));
  const late = new Promise<null>((resolve) => { setTimeout(() => resolve(null), SECONDS * 1_000); });
  try {
    const svg = await Promise.race([drawn, late]);
    if (!svg) return null;
    for (const { x, y, width, height } of boxes) {
      const outline = document.createElementNS("http://www.w3.org/2000/svg", "rect");
      const place = { x: x - crop.x - 1, y: y - crop.y - 1, width: width + 2, height: height + 2 };
      for (const [name, value] of Object.entries({ ...place, fill: "none", stroke: "#e5484d", "stroke-width": 2 })) {
        outline.setAttribute(name, `${value}`);
      }
      svg.append(outline);
    }
    const scale = Math.min(devicePixelRatio || 1, 2);
    // Characters that a page may hold and an XML document may not.
    const text = new XMLSerializer().serializeToString(svg).replace(/[^\t\n\r\u0020-\uD7FF\uE000-\uFFFD\u{10000}-\u{10FFFF}]/gu, "");
    return { svg: text, width: crop.width, height: crop.height, scale };
  } catch { return null; }
}
