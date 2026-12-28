import type { Picked, PickedElement } from "../../../picker/protocol";
import type { Quote } from "../../quote/quotes";
import { localPageUrl } from "../localPage";

const box = ({ x, y, width, height }: PickedElement["box"]) => `${Math.round(width)}×${Math.round(height)} at (${Math.round(x)}, ${Math.round(y)})`;

const opening = ({ tag, id, classes = [], attributes = {} }: PickedElement) => {
  const written = Object.entries({ ...(id ? { id } : {}), ...(classes.length ? { class: classes.join(" ") } : {}), ...attributes });
  return `<${[tag, ...written.map(([name, value]) => (value ? `${name}=${JSON.stringify(value)}` : name))].join(" ")}>`;
};

function lines(element: PickedElement): string[] {
  const { text, components = [], source, selector, styles = {} } = element;
  return [
    opening(element),
    ...(text ? [`text: ${JSON.stringify(text)}`] : []),
    ...(components.length ? [`component: ${components.join(" < ")}`] : []),
    ...(source ? [`source: ${source}`] : []),
    `selector: ${selector}`,
    `box: ${box(element.box)}`,
    `style: ${Object.entries(styles).map(([name, value]) => `${name}: ${value}`).join("; ")}`,
  ];
}

/** What the agent reads about it, in English like everything the console adds for it. */
export function describePicked({ elements, area, view }: Picked): string {
  const several = elements.length > 1;
  const head = [
    ...(area ? [`an area of ${box({ ...area })}${elements.length ? ", which holds:" : ""}`] : []),
    ...(!area && several ? [`${elements.length} elements:`] : []),
  ];
  const parts = elements.map((element, index) => {
    const [first, ...rest] = lines(element);
    return [`${several ? `${index + 1}. ` : ""}${first}`, ...rest.map((line) => `  ${line}`)].join("\n");
  });
  return [...head, ...parts, `window: ${view.width}×${view.height}`].join("\n").slice(0, 9_000);
}

/** The few words that stand for it: the component, or else the element. */
export function labelOfPicked({ elements }: Picked): string {
  const [first] = elements;
  if (!first) return "";
  const words = first.text && first.text.length <= 24 ? ` “${first.text}”` : "";
  const name = first.id ? `#${first.id}` : (first.classes ?? []).slice(0, 1).map((item) => `.${item}`).join("");
  const more = elements.length > 1 ? ` +${elements.length - 1}` : "";
  return `${first.components?.[0] ?? `${first.tag}${name}`}${words}${more}`;
}

export function markQuote(id: string, picked: Picked, note: string, areaName: string): Quote {
  const label = labelOfPicked(picked);
  return {
    from: "page", mark: id, text: describePicked(picked), note: note.trim(),
    label: (picked.area ? [areaName, label].filter(Boolean).join(" · ") : label).slice(0, 200),
    url: localPageUrl(`${picked.page}${picked.path}`) ?? "",
  };
}
