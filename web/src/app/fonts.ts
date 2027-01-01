/** The two kinds of text whose font a person can choose. */
export type FontKind = "text" | "code";

/** What the stylesheet has for each: the fonts that come with Wright, then the system's. */
const SHIPPED: Record<FontKind, string> = { text: "var(--font-sans)", code: "var(--font-mono-default)" };
const SYSTEM: Record<FontKind, string> = {
  text: '-apple-system, BlinkMacSystemFont, "PingFang SC", "Hiragino Sans GB", "Microsoft YaHei", "Segoe UI", sans-serif',
  code: "ui-monospace, SFMono-Regular, Menlo, Consolas, monospace",
};
/** The value of the setting that stands for the font Wright brings. */
export const DEFAULT_FONT: Record<FontKind, string> = { text: "inter", code: "jetbrains" };

/** Good choices when they are installed, with the name people know them by. One of a large family is enough. */
export const RECOMMENDED: Record<FontKind, Record<string, string>> = {
  text: {
    "PingFang SC": "苹方", "Microsoft YaHei": "微软雅黑", "Source Han Sans SC": "思源黑体", "Source Han Sans SC VF": "思源黑体",
    "Noto Sans CJK SC": "思源黑体", "HarmonyOS Sans SC": "鸿蒙黑体", "LXGW WenKai": "霞鹜文楷", "Songti SC": "宋体",
    "Helvetica Neue": "", "Segoe UI": "", Georgia: "",
  },
  code: {
    Menlo: "", "SF Mono": "", "Cascadia Code": "", Consolas: "", "Fira Code": "", "Source Code Pro": "", Hack: "",
    "Maple Mono NF CN": "", "Sarasa Mono SC": "更纱黑体", "LXGW WenKai Mono": "霞鹜文楷等宽",
    "JetBrainsMono Nerd Font Mono": "", "MesloLGS NF": "", "DejaVu Sans Mono": "", "Ubuntu Mono": "",
  },
};

const quoted = (family: string) => `"${family.replace(/["\\\n\r]/g, "")}"`;

/** The CSS fonts for a value of the setting. What a chosen font lacks comes from the default. */
export function fontStack(kind: FontKind, value: string): string {
  if (!value || value === DEFAULT_FONT[kind]) return SHIPPED[kind];
  return value === "system" ? SYSTEM[kind] : `${quoted(value)}, ${SHIPPED[kind]}`;
}

export type FontFace = { present: boolean; fixed: boolean };

/** Whether this browser can draw a family, and whether its letters are all as wide. */
export function measureFonts(families: string[]): Map<string, FontFace> {
  const pen = document.createElement("canvas").getContext("2d");
  const width = (family: string, fallback: string, text: string) => {
    if (!pen) return 0;
    pen.font = `40px ${quoted(family)}, ${fallback}`;
    return pen.measureText(text).width;
  };
  return new Map(families.map((family) => {
    // Without the font, each fallback draws the text itself, and they differ.
    const narrow = width(family, "serif", "iiiill..");
    const present = narrow === width(family, "monospace", "iiiill..")
      && width(family, "serif", "WMmw@") === width(family, "monospace", "WMmw@");
    return [family, { present, fixed: present && Math.abs(narrow - width(family, "serif", "WWWMMM@@")) < 0.5 }];
  }));
}
