import { useCallback, useEffect, useLayoutEffect, useRef, useState, type RefObject } from "react";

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
  return useCallback((key: string) => {
    const now = Date.now();
    let born = tracker.born.get(key);
    if (born === undefined) {
      born = tracker.ready ? now : 0;
      tracker.born.set(key, born);
    }
    return born > 0 && now - born < ENTER_MS;
  }, [tracker]);
}

/** Values that grow the conversation: history and timeline lengths, the live reply, reasoning and tools. */
type Growth = { history: number; content?: string; reasoning?: string; tools?: number; timeline?: number };

/** How far from the end the button back to it appears. */
const JUMP_FROM = 160;
/** Close to the end the way back is short, and the button would cover the answers of a card there. */
const nearEnd = (node: HTMLElement) => node.scrollHeight - node.scrollTop - node.clientHeight < JUMP_FROM;

const sizeOf = (node: HTMLElement) => `${node.clientWidth}x${node.clientHeight}`;

/**
 * Keeps the conversation pinned to the bottom while new output arrives, until
 * the reader scrolls up or jumps elsewhere. A change in any `growth` value
 * means new content; `scrollKey` saves the position when `restore` is on.
 */
export function useStickyScroll(
  scroller: RefObject<HTMLDivElement | null>,
  { restore, scrollKey, growth, followSeq = 0 }: {
    restore: boolean; scrollKey: string; growth: Growth; followSeq?: number;
  },
) {
  const stick = useRef(true);
  const [stuck, setStuck] = useState(true);
  const lastTop = useRef(0);
  const lastSize = useRef("");
  // Content that gets shorter moves the view up as well. Noting where it ended
  // up keeps the scroll event of that from counting as the reader's.
  const pin = useCallback(() => {
    const node = scroller.current;
    if (!node) return;
    node.scrollTo?.({ top: node.scrollHeight });
    lastTop.current = node.scrollTop;
    lastSize.current = sizeOf(node);
  }, [scroller]);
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
    // A resized window lays the text out anew and the browser moves the view, which is not the reader either.
    const relaid = lastSize.current !== "" && lastSize.current !== sizeOf(node);
    lastSize.current = sizeOf(node);
    if (relaid && stick.current) {
      pin();
      return;
    }
    const left = node.scrollHeight - node.scrollTop - node.clientHeight;
    const near = left < 48;
    // Content can grow between a programmatic scroll and its event; only an
    // upward move means the reader left the bottom. Check movedUp before near so
    // gentle trackpad scrolls away from the bottom are never yanked back.
    // Still at the very end, it was the content that got shorter, as when a fold closes frame by frame.
    const movedUp = node.scrollTop < lastTop.current - 1 && left > 1;
    lastTop.current = node.scrollTop;
    if (movedUp) stick.current = false;
    else if (near) stick.current = true;
    setStuck(stick.current || nearEnd(node));
    if (restore) {
      try { sessionStorage.setItem(scrollKey, stick.current ? "bottom" : String(node.scrollTop)); } catch { /* Optional. */ }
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
      if (stick.current) pin();
      else setStuck(nearEnd(node));
    });
    observer.observe(content);
    // The approval dock takes height from the scroller, not from its content.
    observer.observe(node);
    // A card that is laid out anew can be gone for a moment. The browser moves the view up for it,
    // and by the time it says so the content is long again, as if the reader had scrolled.
    const changed = new MutationObserver(() => { if (stick.current) pin(); });
    changed.observe(content, { childList: true, subtree: true });
    return () => { observer.disconnect(); changed.disconnect(); };
  }, [scroller, pin]);
  const { history, content, reasoning, tools, timeline } = growth;
  useLayoutEffect(() => {
    if (stick.current) pin();
  }, [pin, history, content, reasoning, tools, timeline]);
  const lastFollowSeq = useRef(followSeq);
  useLayoutEffect(() => {
    if (followSeq === lastFollowSeq.current) return;
    lastFollowSeq.current = followSeq;
    stick.current = true;
    setStuck(true);
    pin();
    if (restore) {
      try { sessionStorage.setItem(scrollKey, "bottom"); } catch { /* Optional. */ }
    }
  }, [followSeq, pin, restore, scrollKey]);
  const unpin = useCallback(() => { stick.current = false; }, []);
  const toBottom = () => {
    stick.current = true;
    setStuck(true);
    pin();
  };
  return { stuck, onScroll, toBottom, unpin };
}
