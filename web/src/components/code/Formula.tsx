import { useLayoutEffect, useRef } from "react";
import { useLoaded, type Loader } from "./useLoaded";

/** Fetched with its fonts when the first formula shows. */
const katex: Loader<typeof import("./katex").default> = { load: () => import("./katex").then((module) => module.default) };

/** The arrows KaTeX draws get their size as text, which the page's policy refuses; set as a property it holds. */
function allowStyles(box: HTMLElement) {
  for (const svg of box.querySelectorAll("svg[style]")) (svg as SVGElement).style.cssText = svg.getAttribute("style") ?? "";
}

/** A formula, or how it was written until it can be drawn and where it cannot. */
export function Formula({ tex, display }: { tex: string; display: boolean }) {
  const box = useRef<HTMLElement>(null);
  const library = useLoaded(katex);
  // KaTeX builds the elements itself: the page's policy refuses styles that come as text.
  useLayoutEffect(() => {
    const node = box.current;
    if (!node) return;
    try {
      if (!library) throw new Error("not loaded");
      library.render(tex, node, { displayMode: display, throwOnError: true, strict: "ignore", maxSize: 40 });
      allowStyles(node);
      node.classList.remove("as-written");
    } catch {
      node.textContent = tex;
      node.classList.add("as-written");
    }
  }, [library, tex, display]);
  return <span ref={box} className={display ? "formula display" : "formula"} />;
}
