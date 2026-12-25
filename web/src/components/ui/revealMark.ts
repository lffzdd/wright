/** Input that means the reader has moved on from what they were shown. */
const READER_INPUT = ["wheel", "touchmove", "pointerdown", "keydown"] as const;
const FADE_MS = 500;

/** Runs once on the reader's next scroll, click or key; returns a way to stop waiting. */
export function onReaderInput(run: () => void): () => void {
  const stop = () => READER_INPUT.forEach((name) => window.removeEventListener(name, once, true));
  const once = () => { stop(); run(); };
  READER_INPUT.forEach((name) => window.addEventListener(name, once, { capture: true, passive: true }));
  return stop;
}

let clearLast: (() => void) | null = null;

/**
 * Rings the element a jump landed on, in any view, until the reader scrolls, clicks or types; then it
 * fades. Only one element is marked at a time. An attribute, not a class, so a re-render keeps it.
 */
export function markRevealed(target: HTMLElement): () => void {
  clearLast?.();
  let timer: number | undefined;
  target.dataset.reveal = "on";
  const stopWaiting = onReaderInput(() => {
    target.dataset.reveal = "fade";
    timer = window.setTimeout(clear, FADE_MS);
  });
  const clear = () => {
    stopWaiting();
    window.clearTimeout(timer);
    delete target.dataset.reveal;
    if (clearLast === clear) clearLast = null;
  };
  clearLast = clear;
  return clear;
}
