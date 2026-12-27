import type { Box, Pin } from "./protocol";

const CSS_TEXT = `
  :host { all: initial; }
  .catch { position: fixed; inset: 0; cursor: crosshair; touch-action: none; }
  .box, .area { position: fixed; box-sizing: border-box; pointer-events: none; border-radius: 3px; }
  .box { border: 2px solid #3b82f6; background: rgba(59, 130, 246, .12); }
  .box.picked { background: none; box-shadow: 0 0 0 3px rgba(59, 130, 246, .25); }
  .box.mark { border: 1.5px solid #3b82f6; background: none; }
  .area { border: 2px dashed #3b82f6; background: rgba(59, 130, 246, .10); }
  .label, .pin { position: fixed; pointer-events: none; color: #fff; background: #2563eb; white-space: nowrap; }
  .label { padding: 2px 6px; border-radius: 4px; font: 500 11px/16px system-ui, sans-serif; }
  .pin {
    min-width: 20px; height: 20px; padding: 0 5px; border-radius: 10px; box-sizing: border-box;
    font: 600 11px/20px system-ui, sans-serif; text-align: center; box-shadow: 0 1px 4px rgba(0, 0, 0, .3);
  }`;
const LABEL_HEIGHT = 22;

export type Scene = {
  catching: boolean;
  hover: { box: Box; label: string } | null;
  picked: Box[];
  area: Box | null;
  marks: Array<Pin & { box: Box; area: boolean }>;
};

function part(kind: string, box: Partial<Box>, text = ""): HTMLElement {
  const node = document.createElement("div");
  node.className = kind;
  node.textContent = text;
  // Set by script, which a page's policy on styles does not forbid.
  if (box.x !== undefined) node.style.left = `${box.x}px`;
  if (box.y !== undefined) node.style.top = `${box.y}px`;
  if (box.width !== undefined) node.style.width = `${box.width}px`;
  if (box.height !== undefined) node.style.height = `${box.height}px`;
  return node;
}

function labelTop(box: Box): number {
  if (box.y >= LABEL_HEIGHT) return box.y - LABEL_HEIGHT;
  return Math.min(box.y + box.height + 2, innerHeight - LABEL_HEIGHT);
}

/** What the picker draws over the page: in a root of its own, so that neither changes how the other looks. */
export class Layer {
  readonly host = document.createElement("wright-picker");
  readonly catcher = part("catch", {});
  private readonly root = this.host.attachShadow({ mode: "closed" });
  private drawn = "";

  constructor() {
    const sheet = new CSSStyleSheet();
    sheet.replaceSync(CSS_TEXT);
    this.root.adoptedStyleSheets = [sheet];
    Object.assign(this.host.style, {
      position: "fixed", inset: "0", width: "auto", height: "auto", margin: "0", padding: "0", border: "0",
      background: "none", overflow: "visible", pointerEvents: "none", zIndex: "2147483647",
    });
  }

  draw(scene: Scene) {
    const next = JSON.stringify(scene);
    if (next === this.drawn && this.host.isConnected) return;
    const empty = !scene.catching && !scene.marks.length;
    this.show(!empty, scene.catching);
    this.drawn = next;
    const { hover } = scene;
    this.root.replaceChildren(
      ...(scene.catching ? [this.catcher] : []),
      ...scene.marks.map(({ box, area }) => part(area ? "area" : "box mark", box)),
      ...scene.marks.map(({ box, number }) => part("pin", { x: Math.max(box.x - 8, 2), y: Math.max(box.y - 10, 2) }, `${number}`)),
      ...scene.picked.map((box) => part("box picked", box)),
      ...(scene.area ? [part("area", scene.area)] : []),
      ...(hover ? [part("box", hover.box), part("label", { x: Math.max(hover.box.x, 0), y: labelTop(hover.box) }, hover.label)] : []),
    );
  }

  private show(shown: boolean, catching: boolean) {
    this.host.style.pointerEvents = catching ? "auto" : "none";
    if (!shown) { this.host.remove(); return; }
    if (this.host.isConnected) return;
    document.documentElement.append(this.host);
    // Above the page's own dialogs and menus, where the browser can.
    this.host.popover = "manual";
    this.host.showPopover?.();
  }
}
