import { useState } from "react";

/** A field of the workbench. What is typed counts at once; one that must not be empty keeps the last text it had. */
export function useDraftText(saved: string, commit: (text: string) => void, required = false) {
  const [typed, setTyped] = useState<string | null>(null);
  return {
    value: typed ?? saved,
    onChange: ({ target }: { target: { value: string } }) => {
      setTyped(target.value);
      if (!required || target.value.trim()) commit(target.value);
    },
    onBlur: () => setTyped(null),
  };
}
