/**
 * Runs inside a page of this machine that the console shows, before the page's own scripts.
 * It does nothing the user sees until the console asks it to pick.
 */
import { boxOf, describe, labelOf } from "./describe";
import { elementAt, elementsIn, scrollAt } from "./find";
import { Layer, type Scene } from "./layer";
import { drawingOf } from "./picture";
import type { Box, FromPage, Pin, ToPage } from "./protocol";
import { relayFor, relayRequests } from "./relay";

const DRAG = 5;

/** A drawn rectangle, by its distance from the element it was drawn on. */
type Area = { anchor: Element; dx: number; dy: number; width: number; height: number };
type Selection = { elements: Element[]; area: Area | null };

const surround = (boxes: Box[]): Box => {
  const x = Math.min(...boxes.map((box) => box.x));
  const y = Math.min(...boxes.map((box) => box.y));
  const right = Math.max(...boxes.map((box) => box.x + box.width));
  const bottom = Math.max(...boxes.map((box) => box.y + box.height));
  return { x, y, width: right - x, height: bottom - y };
};

const between = (a: { x: number; y: number }, b: { x: number; y: number }): Box => ({
  x: Math.min(a.x, b.x), y: Math.min(a.y, b.y), width: Math.abs(a.x - b.x), height: Math.abs(a.y - b.y),
});

/** Where a drawn area is now: it stays with the element it was drawn on. */
const areaBox = ({ area }: Selection): Box | null => {
  if (!area) return null;
  const { left, top } = area.anchor.getBoundingClientRect();
  return { x: left + area.dx, y: top + area.dy, width: area.width, height: area.height };
};

class Picker {
  private readonly layer = new Layer();
  private readonly marks = new Map<string, Selection>();
  private pins: Pin[] = [];
  private on = false;
  private hover: Element | null = null;
  private picked: Selection | null = null;
  private from: { x: number; y: number } | null = null;
  private drawing: Box | null = null;
  private reported = "";
  private frame = 0;

  constructor(private readonly page: string, private readonly consoles: string[]) {
    const { catcher } = this.layer;
    catcher.addEventListener("pointermove", (event) => this.move(event));
    catcher.addEventListener("pointerdown", (event) => this.press(event));
    catcher.addEventListener("pointerup", (event) => this.release(event));
    catcher.addEventListener("pointerleave", () => { if (!this.from) this.hover = null; });
    catcher.addEventListener("wheel", (event) => { event.preventDefault(); scrollAt(event, this.layer.host); }, { passive: false });
    window.addEventListener("message", (event) => {
      if (event.source === window.parent && this.consoles.includes(event.origin)) this.hear(event.data as ToPage);
    });
    window.addEventListener("keydown", (event) => this.key(event), true);
    document.addEventListener("click", (event) => this.follow(event));
    this.tell({ wright: "ready" });
  }

  private tell(message: FromPage) {
    // Only a console may frame this page, so whoever it is can be told.
    for (const origin of this.consoles) {
      try { window.parent.postMessage(message, origin); } catch { /* not this one */ }
    }
  }

  private hear(message: ToPage) {
    if (message.wright === "pick") {
      this.on = message.on;
      this.hover = null;
      if (!message.on) this.picked = null;
    } else if (message.wright === "drop") this.picked = null;
    else if (message.wright === "pins") this.pins = message.pins;
    else if (message.wright === "keep") { void this.keep(message.id); return; }
    this.run();
  }

  private async keep(id: string) {
    const { picked } = this;
    if (!picked) { this.tell({ wright: "kept", id, drawing: null }); return; }
    this.marks.set(id, picked);
    this.picked = null;
    this.run();
    const boxes = picked.area ? [areaBox(picked) as Box] : picked.elements.map(boxOf);
    const drawing = await drawingOf(picked.area?.anchor ?? picked.elements[0], boxes, surround(boxes), this.layer.host);
    this.tell({ wright: "kept", id, drawing });
  }

  private move(event: PointerEvent) {
    const here = { x: event.clientX, y: event.clientY };
    const area = this.from && between(this.from, here);
    if (area && (this.drawing || Math.max(area.width, area.height) > DRAG)) {
      this.drawing = area;
      this.hover = null;
    } else if (!this.from) this.hover = elementAt(here.x, here.y, this.layer.host);
  }

  private press(event: PointerEvent) {
    event.preventDefault();
    if (event.button !== 0) return;
    this.layer.catcher.setPointerCapture?.(event.pointerId);
    this.from = { x: event.clientX, y: event.clientY };
  }

  private release(event: PointerEvent) {
    const { from, drawing } = this;
    this.from = null;
    this.drawing = null;
    if (!from) return;
    if (drawing) this.pickArea(drawing);
    else this.pick(this.hover ?? elementAt(event.clientX, event.clientY, this.layer.host), event.shiftKey);
  }

  private pickArea(box: Box) {
    const { x, y, width, height } = box;
    const anchor = elementAt(x + width / 2, y + height / 2, this.layer.host) ?? document.documentElement;
    const { left, top } = anchor.getBoundingClientRect();
    const area = { anchor, dx: x - left, dy: y - top, width, height };
    this.picked = { elements: elementsIn(box, this.layer.host), area };
    this.report();
  }

  private pick(element: Element | null, more: boolean) {
    if (!element) return;
    const before = more && this.picked && !this.picked.area ? this.picked.elements : [];
    const others = before.filter((item) => item !== element);
    const elements = others.length < before.length ? others : [...before, element];
    if (!elements.length) return;
    this.picked = { elements, area: null };
    this.hover = null;
    this.report();
  }

  /** The arrow keys go to the element around the highlighted one, or to one inside it. */
  private climb(key: string) {
    const { elements, area } = this.picked ?? { elements: [], area: null };
    const now = this.hover ?? (!area && elements.length === 1 ? elements[0] : null);
    const next = key === "ArrowUp" ? now?.parentElement : now?.firstElementChild;
    if (!next || next === this.layer.host || next.localName === "head") return;
    if (this.hover) this.hover = next;
    else this.pick(next, false);
  }

  private key(event: KeyboardEvent) {
    const toggles = event.code === "KeyD" && event.shiftKey && (event.metaKey || event.ctrlKey) && !event.altKey;
    const picks = this.on && ["Escape", "ArrowUp", "ArrowDown", "Enter"].includes(event.key);
    if (!toggles && !picks) return;
    event.preventDefault();
    event.stopImmediatePropagation();
    if (toggles) this.tell({ wright: "key", key: "toggle" });
    else if (event.key === "Escape") this.tell({ wright: "key", key: "escape" });
    else if (event.key === "Enter") this.pick(this.hover, event.shiftKey);
    else this.climb(event.key);
  }

  /** Another server of this machine has another proxy, which only the console can start. */
  private follow(event: MouseEvent) {
    const elsewhere = event.metaKey || event.ctrlKey || event.shiftKey || event.altKey;
    if (event.defaultPrevented || event.button || elsewhere) return;
    const link = (event.target as Element | null)?.closest?.<HTMLAnchorElement>("a[href]");
    if (!link || link.target && link.target !== "_self" || !/^https?:$/.test(link.protocol)) return;
    if (!/^(localhost|127\.0\.0\.1)$/.test(link.hostname) || link.host === location.host) return;
    event.preventDefault();
    this.tell({ wright: "open", url: link.href });
  }

  private report() {
    const { picked } = this;
    if (!picked) return;
    const area = areaBox(picked);
    const box = area ?? surround(picked.elements.map(boxOf));
    this.reported = JSON.stringify(box);
    this.tell({ wright: "picked", box, picked: {
      elements: picked.elements.map(describe), ...(area ? { area } : {}),
      page: this.page, path: `${location.pathname}${location.search}${location.hash}`,
      view: { width: innerWidth, height: innerHeight },
    } });
  }

  private scene(): Scene {
    const { picked, hover } = this;
    return {
      catching: this.on,
      hover: hover?.isConnected ? { box: boxOf(hover), label: labelOf(hover) } : null,
      picked: picked && !picked.area ? picked.elements.map(boxOf) : [],
      area: this.drawing ?? (picked && areaBox(picked)),
      marks: this.pins.flatMap((pin) => {
        const mark = this.marks.get(pin.id);
        const elements = mark?.elements.filter((item) => item.isConnected) ?? [];
        if (!mark || (mark.area ? !mark.area.anchor.isConnected : !elements.length)) return [];
        return [{ ...pin, area: Boolean(mark.area), box: areaBox(mark) ?? surround(elements.map(boxOf)) }];
      }),
    };
  }

  /** Follows the page while there is something to draw on it: it scrolls, moves and changes. */
  private run() {
    cancelAnimationFrame(this.frame);
    this.layer.draw(this.scene());
    if (this.picked) {
      const box = areaBox(this.picked) ?? surround(this.picked.elements.map(boxOf));
      if (JSON.stringify(box) !== this.reported) {
        this.reported = JSON.stringify(box);
        this.tell({ wright: "moved", box });
      }
    }
    if (this.on || this.pins.length) this.frame = requestAnimationFrame(() => this.run());
  }
}

const { page, consoles } = document.currentScript?.dataset ?? {};
if (page && consoles && window.parent !== window) {
  relayRequests(relayFor(page, new URL(location.href)));
  // Frames inside the page are part of it, and are picked as a whole.
  if (window.parent === window.top) new Picker(page, consoles.split(" "));
}
