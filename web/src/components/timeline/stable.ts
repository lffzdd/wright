import { useMemo, useRef } from "react";
import type { MessageActions } from "./TurnBlock";

/**
 * A handler that keeps its identity while the page around it renders again, and always runs the
 * latest version. Stays undefined while there is no handler.
 */
export function useStableHandler<A extends unknown[]>(handler: ((...args: A) => void) | undefined) {
  const latest = useRef(handler);
  latest.current = handler;
  const offered = handler !== undefined;
  return useMemo(() => offered ? (...args: A) => latest.current?.(...args) : undefined, [offered]);
}

/** The same for the message actions, which come as one object. */
export function useStableActions(actions: MessageActions | undefined): MessageActions | undefined {
  const latest = useRef(actions);
  latest.current = actions;
  const offered = actions !== undefined;
  const forks = actions?.fork !== undefined;
  const keep = actions?.keep !== undefined;
  const toMain = actions?.toMain !== undefined;
  return useMemo(() => offered ? {
    regenerate: (id) => latest.current?.regenerate(id),
    retry: (id) => (latest.current?.retry ?? latest.current?.regenerate)?.(id),
    edit: (id, text) => latest.current?.edit(id, text),
    fork: forks ? (id) => latest.current?.fork?.(id) : undefined,
    toMain: toMain ? (reply, id) => latest.current?.toMain?.(reply, id) : undefined,
    keep: keep ? (id) => latest.current?.keep?.(id) : undefined,
    modelSettings: () => latest.current?.modelSettings?.(),
  } : undefined, [offered, forks, toMain, keep]);
}

/** The previous list while the new one holds the same values. */
export function useStableList<T>(list: T[]): T[] {
  const last = useRef(list);
  const same = last.current.length === list.length && last.current.every((value, index) => value === list[index]);
  if (!same) last.current = list;
  return last.current;
}
