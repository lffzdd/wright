import { useSyncExternalStore, type ReactNode } from "react";
import type { CheckOption } from "../ui/dialogs";

/** A sent message being rewritten in its own bubble. */
export type MessageEdit = {
  /** Message ids repeat between sessions. */
  sessionId: string;
  messageId: string;
  text: string;
  /** What resending removes and what it leaves as it is. */
  message: string;
  body?: ReactNode;
  check?: CheckOption;
  /** Ends the edit, with the new text or null when it was dropped. */
  settle: (text: string | null) => void;
};

let current: MessageEdit | null = null;
const listeners = new Set<() => void>();

function show(next: MessageEdit | null) {
  current = next;
  listeners.forEach((listener) => listener());
}

/** Turns the message into a text box. Resolves `null` when dismissed, or when another edit takes over. */
export function editMessage(options: Omit<MessageEdit, "settle">): Promise<string | null> {
  current?.settle(null);
  return new Promise((resolve) => show({
    ...options, settle: (text) => { show(null); resolve(text); },
  }));
}

/** Drops the open edit, if any. */
export const dropMessageEdit = () => current?.settle(null);

function subscribe(listener: () => void) {
  listeners.add(listener);
  return () => { listeners.delete(listener); };
}

/** The open edit when it is of this message. */
export function useMessageEdit(sessionId: string | undefined, messageId: string | undefined): MessageEdit | null {
  return useSyncExternalStore(subscribe, () =>
    current && current.sessionId === sessionId && current.messageId === messageId ? current : null);
}
