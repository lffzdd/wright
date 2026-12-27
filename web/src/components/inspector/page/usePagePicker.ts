import { useCallback, useContext, useEffect, useMemo, useRef, useState, type RefObject } from "react";
import { keyCombination } from "../../../app/shortcuts";
import { readMessage, type Box, type Drawing, type Picked, type ToPage } from "../../../picker/protocol";
import { useStableHandler } from "../../timeline/stable";
import { useT } from "../../../i18n";
import { localPageUrl } from "../localPage";
import { markQuote } from "./pageMark";
import { PageMarksContext } from "./pageMarks";
import { pictureOf } from "./picture";

/** Longer than the page gives its picture. */
const PICTURE_MS = 12_000;
export const PICK_SHORTCUT = "Mod+Shift+KeyD";

type Selection = { picked: Picked; box: Box };

/** Points at parts of the page in `frame`; the script the console adds to the page does the drawing there. */
export function usePagePicker(
  frame: RefObject<HTMLIFrameElement | null>, shown: boolean, onOpen: (url: string) => void,
) {
  const tr = useT();
  const target = useContext(PageMarksContext);
  /** The page that answers, with a new object each time one loads. */
  const [page, setPage] = useState<{ origin: string } | null>(null);
  const [on, setOn] = useState(false);
  const [selection, setSelection] = useState<Selection | null>(null);
  const [saving, setSaving] = useState(false);
  const pictures = useRef(new Map<string, (drawing: Drawing | null) => void>());

  const origin = page?.origin;
  const tell = useCallback((message: ToPage) => {
    if (origin) frame.current?.contentWindow?.postMessage(message, origin);
  }, [frame, origin]);
  const drop = useCallback(() => { setSelection(null); tell({ wright: "drop" }); }, [tell]);
  const toggle = useCallback((next?: boolean) => { setSelection(null); setOn((now) => next ?? !now); }, []);

  const hear = useStableHandler((event: MessageEvent) => {
    if (!frame.current || event.source !== frame.current.contentWindow) return;
    const message = readMessage(event.data);
    if (!message) return;
    switch (message.wright) {
      case "ready": setPage({ origin: event.origin }); setSelection(null); break;
      case "picked": if (on && !saving) setSelection({ picked: message.picked, box: message.box }); break;
      case "moved": setSelection((now) => now && { ...now, box: message.box }); break;
      case "kept": pictures.current.get(message.id)?.(message.drawing); break;
      case "key":
        if (message.key === "toggle") toggle();
        else if (selection) drop();
        else toggle(false);
        break;
      case "open": { const url = localPageUrl(message.url); if (url) onOpen(url); }
    }
  });
  useEffect(() => {
    if (!hear) return;
    window.addEventListener("message", hear);
    return () => window.removeEventListener("message", hear);
  }, [hear]);

  const active = on && shown && target !== null;
  useEffect(() => {
    if (!page) return;
    tell({ wright: "pick", on: active });
    // The arrow keys and Escape are pressed in the page.
    if (active) frame.current?.focus();
  }, [page, active, tell, frame]);

  const marks = target?.marks;
  const pins = useMemo(() => (marks ?? []).flatMap(({ mark }, index) => (
    mark ? [{ id: mark, number: index + 1 }] : [])), [marks]);
  useEffect(() => { if (page) tell({ wright: "pins", pins }); }, [page, pins, tell]);
  // The message went out with them, so pointing is done.
  const had = useRef(0);
  useEffect(() => {
    if (had.current && !pins.length) setOn(false);
    had.current = pins.length;
  }, [pins]);

  const onKey = useStableHandler((event: KeyboardEvent) => {
    if (event.defaultPrevented) return;
    if (keyCombination(event) === PICK_SHORTCUT) { event.preventDefault(); toggle(); }
  });
  const listens = shown && page !== null && target !== null;
  useEffect(() => {
    if (!listens || !onKey) return;
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [listens, onKey]);

  const save = async (note: string, send: boolean) => {
    if (!selection || !target || saving) return;
    setSaving(true);
    const id = crypto.randomUUID().slice(0, 8);
    const drawing = await new Promise<Drawing | null>((resolve) => {
      pictures.current.set(id, resolve);
      window.setTimeout(() => resolve(null), PICTURE_MS);
      tell({ wright: "keep", id });
    });
    pictures.current.delete(id);
    const picture = drawing && await pictureOf(drawing).catch(() => null);
    await target.add(markQuote(id, selection.picked, note, tr("web.page.area")), picture, send);
    setSaving(false);
    setSelection(null);
    if (send) setOn(false);
    else frame.current?.focus();
  };
  return { ready: page !== null && target !== null, on: active, selection, saving, toggle, drop, save };
}
