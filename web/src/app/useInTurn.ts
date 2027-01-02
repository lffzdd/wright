import { useCallback, useRef } from "react";

/** Starts each change once the one before has ended. Sent together, they could be saved in another order. */
export function useInTurn() {
  const last = useRef<Promise<unknown>>(Promise.resolve());
  return useCallback(<T>(change: () => Promise<T>): Promise<T> => {
    const mine = last.current.then(change, change);
    last.current = mine;
    return mine;
  }, []);
}
