import { useEffect, useLayoutEffect, useRef, useState, type RefObject } from "react";
import type { RevealCall } from "./StepGroup";

const ENTER_MS = 400;

/**
 * Says whether an item should play its entrance. Items are keyed by what they
 * are (a tool call, a turn's reply), not by where they render, so a live item
 * moving into the record keeps its first-seen time and does not replay.
 * Everything present when a session first renders counts as already seen.
 */
export function useEntrance(sessionId: string) {
  const ref = useRef({ session: sessionId, ready: false, born: new Map<string, number>() });
  if (ref.current.session !== sessionId) ref.current = { session: sessionId, ready: false, born: new Map() };
  const tracker = ref.current;
  useEffect(() => { tracker.ready = true; });
  const now = Date.now();
  return (key: string) => {
    let born = tracker.born.get(key);
    if (born === undefined) {
      born = tracker.ready ? now : 0;
      tracker.born.set(key, born);
    }
    return born > 0 && now - born < ENTER_MS;
  };
}

/** Values that grow the conversation: history and timeline lengths, the live reply, reasoning and tools. */
type Growth = { history: number; content?: string; reasoning?: string; tools?: number; timeline?: number };

/**
 * Keeps the conversation pinned to the bottom while new output arrives, until
 * the reader scrolls up or jumps elsewhere. A change in any `growth` value
 * means new content; `scrollKey` saves the position when `restore` is on.
 */
export function useStickyScroll(
  scroller: RefObject<HTMLDivElement | null>,
  { restore, scrollKey, growth }: { restore: boolean; scrollKey: string; growth: Growth },
) {
  const stick = useRef(true);
  const [stuck, setStuck] = useState(true);
  const lastTop = useRef(0);
  useLayoutEffect(() => {
    if (!restore || !scroller.current) return;
    try {
      const saved = sessionStorage.getItem(scrollKey);
      if (saved && saved !== "bottom") {
        stick.current = false;
        lastTop.current = Number(saved);
        scroller.current.scrollTop = lastTop.current;
        setStuck(false);
      }
    } catch { /* Private browsing can disable storage. */ }
  }, [restore, scrollKey, scroller]);
  const onScroll = () => {
    const node = scroller.current;
    if (!node) return;
    const near = node.scrollHeight - node.scrollTop - node.clientHeight < 48;
    // Content can grow between a programmatic scroll and its event; only an
    // upward move means the reader left the bottom.
    const movedUp = node.scrollTop < lastTop.current - 1;
    lastTop.current = node.scrollTop;
    if (near) stick.current = true;
    else if (movedUp) stick.current = false;
    setStuck(stick.current);
    if (restore) {
      try { sessionStorage.setItem(scrollKey, near ? "bottom" : String(node.scrollTop)); } catch { /* Optional. */ }
    }
  };
  useEffect(() => {
    const node = scroller.current;
    if (!node) return;
    const release = () => {
      stick.current = false;
      setStuck(false);
    };
    node.addEventListener("tocjump", release);
    return () => node.removeEventListener("tocjump", release);
  }, [scroller]);
  useEffect(() => {
    // Markdown, code blocks and images can grow after the commit that scrolled
    // to the bottom; keep a stuck view pinned while the content settles.
    const node = scroller.current;
    const content = node?.firstElementChild;
    if (!node || !content || typeof ResizeObserver === "undefined") return;
    const observer = new ResizeObserver(() => {
      if (stick.current) node.scrollTo?.({ top: node.scrollHeight });
    });
    observer.observe(content);
    // The approval dock takes height from the scroller, not from its content.
    observer.observe(node);
    return () => observer.disconnect();
  }, [scroller]);
  const { history, content, reasoning, tools, timeline } = growth;
  useLayoutEffect(() => {
    if (stick.current) scroller.current?.scrollTo?.({ top: scroller.current.scrollHeight });
  }, [scroller, history, content, reasoning, tools, timeline]);
  const toBottom = () => {
    stick.current = true;
    setStuck(true);
    scroller.current?.scrollTo?.({ top: scroller.current.scrollHeight });
  };
  return { stuck, onScroll, toBottom };
}

/** How long a highlight takes to fade, and how long a miss notice stays up. */
const REVEAL_FADE_MS = 500;
const REVEAL_MISS_MS = 3000;
/** Frames the target must stand still to count as settled, and the most a reveal spends getting there. */
const STILL_FRAMES = 5;
const REVEAL_FRAMES = 300;

const escapeAttr = (value: string) => value.replace(/["\\]/g, "\\$&");

/** The element a reveal points at, then the turn's prompt as a fallback. */
function revealSelectors(reveal: RevealCall) {
  let exact = "";
  if (reveal.agentTaskId) exact = `[data-agent-task-id="${escapeAttr(reveal.agentTaskId)}"]`;
  else if (reveal.callId) exact = `[data-call-id="${escapeAttr(reveal.callId)}"]`;
  else if (reveal.contextId) exact = `[data-context-id="${escapeAttr(reveal.contextId)}"]`;
  const fallback = reveal.tocId ? `[data-toc-id="${escapeAttr(reveal.tocId)}"]` : "";
  return { exact, fallback };
}

/** Input that means the reader has moved on from what was revealed. */
const READER_INPUT = ["wheel", "touchmove", "pointerdown", "keydown"] as const;

/**
 * Scrolls to the element a reveal asks for and highlights it once it is in view, until the reader
 * scrolls, clicks or types. Says when it could not be found.
 */
export function useRevealCall(scroller: RefObject<HTMLDivElement | null>, reveal: RevealCall | null) {
  const [missed, setMissed] = useState(false);
  useEffect(() => {
    if (!reveal) return;
    let missTimer: number | undefined;
    let fadeTimer: number | undefined;
    let frame = 0;
    let shown: HTMLElement | undefined;
    const { exact, fallback } = revealSelectors(reveal);
    const later = (run: () => void) => { frame = window.requestAnimationFrame(run); };
    const stopListening = () => READER_INPUT.forEach((name) => window.removeEventListener(name, release, true));
    // The reader took over: stop scrolling for them, and let the highlight fade.
    const release = () => {
      stopListening();
      window.cancelAnimationFrame(frame);
      const target = shown;
      if (!target) return;
      target.classList.replace("reveal-flash", "reveal-fade");
      fadeTimer = window.setTimeout(() => target.classList.remove("reveal-fade"), REVEAL_FADE_MS);
    };
    const land = (target: HTMLElement) => {
      shown = target;
      target.classList.remove("reveal-fade");
      target.classList.add("reveal-flash");
    };
    // What is around the target may still unfold or load, before and during the scroll. So go once it
    // stands still, and when the scroll has stopped, look again whether it is where it should be.
    const settle = (
      node: HTMLElement, target: HTMLElement, last: { offset: number; still: number }, frames: number,
    ) => {
      const offset = target.getBoundingClientRect().top - node.getBoundingClientRect().top;
      const still = Math.abs(offset - last.offset) < 0.5 ? last.still + 1 : 0;
      const next = (count: number) => later(() => settle(node, target, { offset, still: count }, frames - 1));
      if (still < STILL_FRAMES && frames > 0) return next(still);
      const furthest = Math.max(0, node.scrollHeight - node.clientHeight);
      const top = Math.min(furthest, Math.max(0, offset + node.scrollTop - node.clientHeight / 3));
      if (Math.abs(top - node.scrollTop) < 2 || frames <= 0) return land(target);
      if (typeof node.scrollTo === "function") node.scrollTo({ top, behavior: "smooth" });
      else node.scrollTop = top;
      next(0);
    };
    // A step group opened for this reveal renders its cards a frame or two later.
    const attempt = (tries: number) => {
      const node = scroller.current;
      // The exact element first; once the retries run out, the turn's prompt.
      const find = (selector: string) => selector ? node?.querySelector<HTMLElement>(selector) ?? null : null;
      const target = find(exact) ?? (tries === 0 || !exact ? find(fallback) : null);
      if (!target && tries > 0) return later(() => attempt(tries - 1));
      if (!node || !target) {
        setMissed(true);
        missTimer = window.setTimeout(() => setMissed(false), REVEAL_MISS_MS);
        return;
      }
      setMissed(false);
      // Same as an outline jump: leave the bottom so new output does not pull the view away.
      node.dispatchEvent(new Event("tocjump"));
      settle(node, target, { offset: Infinity, still: 0 }, REVEAL_FRAMES);
    };
    READER_INPUT.forEach((name) => window.addEventListener(name, release, { capture: true, passive: true }));
    later(() => attempt(3));
    return () => {
      stopListening();
      window.cancelAnimationFrame(frame);
      window.clearTimeout(missTimer);
      window.clearTimeout(fadeTimer);
      shown?.classList.remove("reveal-flash", "reveal-fade");
    };
  }, [reveal, scroller]);
  return missed;
}
