/**
 * Follows the pointer until it is released, or until the system takes it away, as a touch gesture does.
 * `bodyClass` marks the page meanwhile. The returned function drops the drag without calling `onEnd`,
 * for a component that goes away in the middle of one.
 */
export function followPointer(
  bodyClass: string, onMove: (event: PointerEvent) => void, onEnd?: () => void,
): () => void {
  const drop = () => {
    window.removeEventListener("pointermove", onMove);
    window.removeEventListener("pointerup", stop);
    window.removeEventListener("pointercancel", stop);
    document.body.classList.remove(bodyClass);
    delete document.body.dataset.dragging;
  };
  const stop = () => {
    drop();
    onEnd?.();
  };
  document.body.classList.add(bodyClass);
  document.body.dataset.dragging = "";
  window.addEventListener("pointermove", onMove);
  window.addEventListener("pointerup", stop);
  window.addEventListener("pointercancel", stop);
  return drop;
}
