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

/** How long a revealed tool card stays highlighted, and how long a miss notice stays up. */
const REVEAL_FLASH_MS = 2000;
const REVEAL_MISS_MS = 3000;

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

/** Scrolls to, and flashes, the element a reveal asks for; says when it could not be found. */
export function useRevealCall(scroller: RefObject<HTMLDivElement | null>, reveal: RevealCall | null) {
  const [missed, setMissed] = useState(false);
  useEffect(() => {
    if (!reveal) return;
    let flashTimer: number | undefined;
    let missTimer: number | undefined;
    let frame = 0;
    const { exact, fallback } = revealSelectors(reveal);
    // A step group opened for this reveal renders its cards a frame or two later.
    const attempt = (tries: number) => {
      const node = scroller.current;
      // The exact element first; once the retries run out, the turn's prompt.
      const find = (selector: string) => selector ? node?.querySelector<HTMLElement>(selector) ?? null : null;
      const target = find(exact) ?? (tries === 0 || !exact ? find(fallback) : null);
      if (!target && tries > 0) {
        frame = window.requestAnimationFrame(() => attempt(tries - 1));
        return;
      }
      if (!node || !target) {
        setMissed(true);
        missTimer = window.setTimeout(() => setMissed(false), REVEAL_MISS_MS);
        return;
      }
      setMissed(false);
      // Same as an outline jump: leave the bottom so new output does not pull the view away.
      node.dispatchEvent(new Event("tocjump"));
      const offset = target.getBoundingClientRect().top - node.getBoundingClientRect().top;
      const top = Math.max(0, offset + node.scrollTop - node.clientHeight / 3);
      if (typeof node.scrollTo === "function") node.scrollTo({ top, behavior: "smooth" });
      else node.scrollTop = top;
      target.classList.remove("reveal-flash");
      void target.offsetWidth;
      target.classList.add("reveal-flash");
      flashTimer = window.setTimeout(() => target.classList.remove("reveal-flash"), REVEAL_FLASH_MS);
    };
    frame = window.requestAnimationFrame(() => attempt(3));
    return () => {
      window.cancelAnimationFrame(frame);
      window.clearTimeout(flashTimer);
      window.clearTimeout(missTimer);
    };
  }, [reveal, scroller]);
  return missed;
}
