import { useEffect, useState, useSyncExternalStore } from "react";
import { paintedTheme, type Theme } from "../../theme";
import { loadOnce, type Loader } from "./useLoaded";

export type DiagramPicture = { src: string; large: string; width: number; height: number };
/** `failed` when the text is no diagram that can be drawn; neither while it is being drawn. */
export type DiagramState = { picture?: DiagramPicture; failed: boolean };

const mermaid: Loader<typeof import("mermaid").default> = { load: () => import("mermaid").then((module) => module.default) };

/** The page's own fonts do not reach into a picture, and a label must be measured in the font it is drawn in. */
const FONT = '-apple-system, BlinkMacSystemFont, "Segoe UI", "PingFang SC", "Microsoft YaHei", "Noto Sans CJK SC", sans-serif';
/** A diagram seen on the whole window is drawn larger than between two paragraphs. */
const LARGE = 2;
const CACHE_LIMIT = 60;
const drawn = new Map<string, DiagramPicture>();

const color = (name: string) => getComputedStyle(document.documentElement).getPropertyValue(name).trim();

function themeConfig(theme: Theme) {
  const text = color("--text-primary");
  const line = color("--text-muted");
  return {
    theme: "base" as const,
    fontFamily: FONT,
    themeVariables: {
      darkMode: theme === "dark", fontFamily: FONT, fontSize: "14px",
      background: color("--bg-card"), primaryColor: color("--bg-card-secondary"), primaryTextColor: text,
      primaryBorderColor: color("--accent"), lineColor: line, textColor: text,
      noteBkgColor: color("--bg-card-hover"), noteTextColor: text, noteBorderColor: color("--border-strong"),
      sequenceNumberColor: color("--bg-card"),
    },
    output: { cssVariables: false },
  };
}

const asPicture = (svg: string, width: number, height: number) => "data:image/svg+xml;charset=utf-8,"
  + encodeURIComponent(svg.replace('width="100%"', `width="${width}" height="${height}"`).replace("max-width:", "--w:"));

async function drawDiagram(code: string, theme: Theme): Promise<DiagramPicture> {
  const library = await loadOnce(mermaid);
  const { svg, width, height } = await library.render("diagram", code, { config: themeConfig(theme) });
  return { src: asPicture(svg, width, height), large: asPicture(svg, width * LARGE, height * LARGE), width, height };
}

function watchTheme(changed: () => void) {
  const observer = new MutationObserver(changed);
  observer.observe(document.documentElement, { attributeFilter: ["class"] });
  return () => observer.disconnect();
}

/** The text of a diagram as a picture. A picture cannot run or load anything, whatever the text says. */
export function useDiagram(code: string, ready: boolean): DiagramState {
  const theme = useSyncExternalStore(watchTheme, paintedTheme);
  const key = `${theme}\n${code}`;
  const [failed, setFailed] = useState<string>();
  const [, setDrawn] = useState<string>();
  useEffect(() => {
    if (!ready || drawn.has(key)) return;
    let current = true;
    drawDiagram(code, theme).then((picture) => {
      drawn.set(key, picture);
      const oldest = drawn.keys().next().value;
      if (drawn.size > CACHE_LIMIT && oldest !== undefined) drawn.delete(oldest);
      if (current) setDrawn(key);
    }, () => { if (current) setFailed(key); });
    return () => { current = false; };
  }, [key, code, theme, ready]);
  return { picture: ready ? drawn.get(key) : undefined, failed: failed === key };
}
