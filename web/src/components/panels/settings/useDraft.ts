import { useState } from "react";

/**
 * What a person is entering, which starts from the saved value and follows it.
 * It follows while rendering: an effect would run after the field is on screen
 * and take away what was typed in the meantime.
 */
export function useDraft<T extends string | number>(saved: T) {
  const [draft, setDraft] = useState(saved);
  const [followed, setFollowed] = useState(saved);
  if (!Object.is(followed, saved)) {
    setFollowed(saved);
    setDraft(saved);
  }
  return [draft, setDraft] as const;
}
