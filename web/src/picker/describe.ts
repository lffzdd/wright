import type { Box, PickedElement } from "./protocol";

const STYLES = ["color", "background-color", "font-size", "font-family", "display", "position"];
const TEXT = 200;
const COMPONENTS = 5;

export function boxOf(element: Element): Box {
  const { left, top, width, height } = element.getBoundingClientRect();
  return { x: Math.round(left), y: Math.round(top), width: Math.round(width), height: Math.round(height) };
}

const parentOf = (element: Element): Element | null => {
  const root = element.getRootNode();
  return element.parentElement ?? (root instanceof ShadowRoot ? root.host : null);
};

function step(element: Element): string {
  const tag = element.localName;
  const siblings = [...(element.parentElement?.children ?? [])].filter((item) => item.localName === tag);
  return siblings.length > 1 ? `${tag}:nth-of-type(${siblings.indexOf(element) + 1})` : tag;
}

/** A path that finds the element again; it starts at the nearest id that is the only one of its name. */
export function selectorOf(element: Element): string {
  const steps: string[] = [];
  for (let node: Element | null = element; node; node = parentOf(node)) {
    const root = node.getRootNode() as Document | ShadowRoot;
    const byId = node.id && `#${CSS.escape(node.id)}`;
    if (byId && root.querySelectorAll?.(byId).length === 1) {
      steps.unshift(byId);
      if (!(root instanceof ShadowRoot)) break;
    } else steps.unshift(step(node));
    if (node.localName === "body") break;
  }
  return steps.join(" > ");
}

type Origin = { components: string[]; source: string };
type Loose = Record<string, unknown> | null | undefined;

const nameOf = (type: unknown): string => {
  type Named = { displayName?: string; name?: string; render?: { name?: string } };
  const { displayName, name, render } = (type ?? {}) as Named;
  return displayName || name || render?.name || "";
};

/** The project's file in the stack React keeps for an element, without the line, which is that of the served code. */
function fileInStack(stack: string): string {
  for (const line of stack.split("\n").slice(1)) {
    const place = line.match(/(?:https?:\/\/[^/\s)]+|webpack-internal:\/\/\/(?:\([^)]*\)\/)?\.|file:\/\/)(\/[^\s):?]+\.[jt]sx?)/);
    if (place && !/node_modules|\/@|\/chunk-|\/_next\/|react/i.test(place[1])) return place[1].replace(/^\//, "");
  }
  return "";
}

function fromReact(element: Element): Origin | null {
  const key = Object.keys(element).find((name) => /^__react(Fiber|InternalInstance)\$/.test(name));
  if (!key) return null;
  const components: string[] = [];
  let source = "";
  let fiber = (element as unknown as Record<string, Loose>)[key];
  for (let depth = 0; fiber && depth < 200 && components.length < COMPONENTS; depth += 1) {
    const written = fiber._debugSource as { fileName?: string; lineNumber?: number } | undefined;
    const stack = (fiber._debugStack as { stack?: string } | undefined)?.stack;
    if (!source && written?.fileName) source = `${written.fileName}:${written.lineNumber}`;
    else if (!source && typeof stack === "string") source = fileInStack(stack);
    const name = typeof fiber.type === "string" ? "" : nameOf(fiber.type);
    // Names the build made short say nothing.
    if (name.length > 2 && components.at(-1) !== name) components.push(name);
    fiber = fiber.return as Loose;
  }
  return { components, source };
}

function fromVue(element: Element): Origin | null {
  let instance = (element as unknown as { __vueParentComponent?: Loose }).__vueParentComponent;
  if (!instance) return null;
  const components: string[] = [];
  let source = "";
  while (instance && components.length < COMPONENTS) {
    const type = instance.type as { __file?: string; name?: string; __name?: string } | undefined;
    source ||= type?.__file ?? "";
    const name = type?.name || type?.__name || type?.__file?.split("/").pop()?.replace(/\.vue$/, "");
    if (name) components.push(name);
    instance = instance.parent as Loose;
  }
  return { components, source };
}

function fromSvelte(element: Element): Origin | null {
  type Written = { __svelte_meta?: { loc?: { file: string; line: number } } };
  const { loc } = (element as unknown as Written).__svelte_meta ?? {};
  return loc ? { components: [], source: `${loc.file}:${loc.line}` } : null;
}

/** What the framework in the page, in a development build, tells of where the element was written. */
export function originOf(element: Element): Origin {
  for (let node: Element | null = element; node; node = parentOf(node)) {
    const found = fromReact(node) ?? fromVue(node) ?? fromSvelte(node);
    if (found) return found;
  }
  return { components: [], source: "" };
}

function attributesOf(element: Element): Record<string, string> {
  const secret = element instanceof HTMLInputElement && element.type === "password";
  return Object.fromEntries([...element.attributes]
    .filter(({ name }) => !["id", "class", "style"].includes(name) && !(secret && name === "value"))
    .slice(0, 12).map(({ name, value }) => [name, value.slice(0, TEXT)]));
}

const plain = (value: string) => value.replace(/\s+/g, " ").trim().slice(0, TEXT);

export function describe(element: Element): PickedElement {
  const computed = getComputedStyle(element);
  return {
    tag: element.localName, id: element.id, classes: [...element.classList].slice(0, 20),
    attributes: attributesOf(element),
    // Unlike textContent it leaves out what is hidden.
    text: plain((element as HTMLElement).innerText ?? element.textContent ?? ""),
    selector: selectorOf(element), box: boxOf(element),
    styles: Object.fromEntries(STYLES.map((name) => [name, computed.getPropertyValue(name)])),
    ...originOf(element),
  };
}

/** The label at a highlighted element. */
export function labelOf(element: Element): string {
  const [component] = originOf(element).components;
  const name = element.id ? `#${element.id}` : [...element.classList].slice(0, 2).map((item) => `.${item}`).join("");
  return `${component ? `${component} · ` : ""}${element.localName}${name}`.slice(0, 60);
}
