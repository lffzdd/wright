import { useRef, useState } from "react";
import { api } from "../../../api";
import { measureFonts, type FontFace } from "../../../app/fonts";

/** The fonts of the computer Wright runs on that this browser can draw. Read once, when somebody is about to choose. */
export function useInstalledFonts() {
  const [fonts, setFonts] = useState<Map<string, FontFace> | null>(null);
  const asked = useRef(false);
  const prepare = () => {
    if (asked.current) return;
    asked.current = true;
    api.fonts().then(({ families }) => {
      setFonts(new Map([...measureFonts(families)].filter(([, face]) => face.present)));
    }).catch(() => { asked.current = false; setFonts(new Map()); });
  };
  return { fonts, prepare };
}
export type InstalledFonts = ReturnType<typeof useInstalledFonts>;
