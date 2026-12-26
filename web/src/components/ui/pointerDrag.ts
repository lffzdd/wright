/**
 * Follows the pointer until it is released, or until the system takes it away, as a touch gesture does.
 * `bodyClass` marks the page meanwhile.
 */
export function followPointer(bodyClass: string, onMove: (event: PointerEvent) => void, onEnd?: () => void): void {
  const stop = () => {
    window.removeEventListener("pointermove", onMove);
    window.removeEventListener("pointerup", stop);
    window.removeEventListener("pointercancel", stop);
    document.body.classList.remove(bodyClass);
    onEnd?.();
  };
  document.body.classList.add(bodyClass);
  window.addEventListener("pointermove", onMove);
  window.addEventListener("pointerup", stop);
  window.addEventListener("pointercancel", stop);
}
