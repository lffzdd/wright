import { useCallback, useEffect, useRef } from "react";

const NEAR = 24;

/**
 * Keeps a scroll box at the end of its content while `following`. Afterwards it rests at the start
 * of the element marked `data-pin`, or at the top with `rest: "top"`. Scrolling away or touching
 * the content lets go of it; scrolling back to that place takes hold again. Content that loads or
 * grows does not move a box let go of.
 */
export function usePinnedScroll(following: boolean, rest: "mark" | "top" = "mark") {
  const box = useRef<HTMLDivElement>(null);
  const pinned = useRef(true);
  const placed = useRef(0);

  const target = useCallback(() => {
    const node = box.current;
    if (!node) return 0;
    const end = Math.max(0, node.scrollHeight - node.clientHeight);
    if (!following && rest === "top") return 0;
    const mark = following ? null : node.querySelector("[data-pin]");
    if (!mark) return end;
    return Math.min(end, mark.getBoundingClientRect().top - node.getBoundingClientRect().top + node.scrollTop);
  }, [following, rest]);

  useEffect(() => {
    const node = box.current;
    if (!node) return;
    const place = () => {
      if (!pinned.current) return;
      node.scrollTop = target();
      placed.current = node.scrollTop;
    };
    place();
    if (typeof ResizeObserver === "undefined" || !node.firstElementChild) return;
    const observer = new ResizeObserver(place);
    observer.observe(node.firstElementChild);
    return () => observer.disconnect();
  }, [target]);

  const onScroll = () => {
    const top = box.current?.scrollTop ?? 0;
    // The echo of our own move, which may arrive after the content has grown again.
    if (Math.abs(top - placed.current) <= 1) return;
    placed.current = top;
    pinned.current = Math.abs(top - target()) <= NEAR;
  };
  // Opening a step makes the content grow: that must not carry the step out of view.
  const onClickCapture = () => { pinned.current = false; };
  return { ref: box, onScroll, onClickCapture };
}
