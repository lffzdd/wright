/**
 * What the console and the script inside a previewed page tell each other.
 * The page is not trusted: the console checks what comes, and a message of it never sends anything to the agent.
 */

export type Box = { x: number; y: number; width: number; height: number };

/** One element as the agent gets it described. */
export type PickedElement = {
  tag: string;
  id?: string;
  classes?: string[];
  attributes?: Record<string, string>;
  text?: string;
  selector: string;
  box: Box;
  styles?: Record<string, string>;
  /** Names of the components it is part of, the innermost first. */
  components?: string[];
  /** The file the innermost of them is written in, where the framework tells. */
  source?: string;
};

export type Picked = {
  elements: PickedElement[];
  /** The rectangle the user drew; its elements are what it holds. */
  area?: Box;
  /** The page's server, and the address inside it. */
  page: string;
  path: string;
  view: { width: number; height: number };
};

/** A part of the page as an SVG, in the size it has there; `scale` is how much finer its picture should be. */
export type Drawing = { svg: string; width: number; height: number; scale: number };

/** A saved mark, numbered on the page. */
export type Pin = { id: string; number: number };

export type ToPage =
  | { wright: "pick"; on: boolean }
  /** What is picked now becomes this mark, with a drawing of it if one can be made. */
  | { wright: "keep"; id: string }
  | { wright: "drop" }
  | { wright: "pins"; pins: Pin[] };

export type FromPage =
  | { wright: "ready" }
  | { wright: "picked"; picked: Picked; box: Box }
  /** What is picked moved, for example as the page scrolled. */
  | { wright: "moved"; box: Box }
  | { wright: "kept"; id: string; drawing: Drawing | null }
  | { wright: "key"; key: "toggle" | "escape" }
  /** A link to another server of this machine was followed. */
  | { wright: "open"; url: string };

const LARGEST_DRAWING = 20_000_000;
const isRecord = (value: unknown): value is Record<string, unknown> => typeof value === "object" && value !== null;
const isNumber = (value: unknown): value is number => typeof value === "number" && Number.isFinite(value);
const text = (value: unknown, limit: number) => (typeof value === "string" ? value.slice(0, limit) : "");

function boxOf(value: unknown): Box | null {
  if (!isRecord(value)) return null;
  const { x, y, width, height } = value;
  return isNumber(x) && isNumber(y) && isNumber(width) && isNumber(height) ? { x, y, width, height } : null;
}

function drawingOf(value: unknown): Drawing | null {
  if (!isRecord(value)) return null;
  const { svg, width, height, scale } = value;
  if (typeof svg !== "string" || svg.length > LARGEST_DRAWING) return null;
  if (!isNumber(width) || !isNumber(height) || !isNumber(scale)) return null;
  const fits = width >= 1 && height >= 1 && Math.max(width, height) <= 2_000;
  return fits ? { svg, width, height, scale: Math.min(Math.max(scale, 1), 2) } : null;
}

const texts = (value: unknown, count: number, limit: number) => (
  Array.isArray(value) ? value.slice(0, count).map((item) => text(item, limit)).filter(Boolean) : []);

const pairs = (value: unknown) => (isRecord(value)
  ? Object.fromEntries(Object.entries(value).slice(0, 12).map(([name, item]) => [name.slice(0, 60), text(item, 200)]))
  : {});

function elementOf(value: unknown): PickedElement[] {
  const box = isRecord(value) ? boxOf(value.box) : null;
  if (!isRecord(value) || !box || !text(value.tag, 60)) return [];
  return [{
    tag: text(value.tag, 60), id: text(value.id, 120), classes: texts(value.classes, 20, 80),
    attributes: pairs(value.attributes), text: text(value.text, 200), selector: text(value.selector, 600), box,
    styles: pairs(value.styles), components: texts(value.components, 6, 80), source: text(value.source, 300),
  }];
}

/** A message of the page in the shape it must have, or null. */
export function readMessage(data: unknown): FromPage | null {
  if (!isRecord(data)) return null;
  const box = boxOf(data.box);
  switch (data.wright) {
    case "ready": return { wright: "ready" };
    case "moved": return box && { wright: "moved", box };
    case "key": return data.key === "toggle" || data.key === "escape" ? { wright: "key", key: data.key } : null;
    case "open": return { wright: "open", url: text(data.url, 2_000) };
    case "kept": return { wright: "kept", id: text(data.id, 60), drawing: drawingOf(data.drawing) };
    case "picked": {
      const { picked } = data;
      if (!box || !isRecord(picked) || !Array.isArray(picked.elements)) return null;
      const area = boxOf(picked.area);
      const view = isRecord(picked.view) ? picked.view : {};
      const path = text(picked.path, 1_000);
      return { wright: "picked", box, picked: {
        elements: picked.elements.slice(0, 12).flatMap(elementOf),
        ...(area ? { area } : {}),
        page: text(picked.page, 100),
        path: path.startsWith("/") ? path : "/",
        view: { width: isNumber(view.width) ? view.width : 0, height: isNumber(view.height) ? view.height : 0 },
      } };
    }
    default: return null;
  }
}
