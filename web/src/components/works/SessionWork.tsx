import { CaretDown } from "@phosphor-icons/react";
import { useCallback, useEffect, useLayoutEffect, useRef, useState, type ReactNode, type RefObject } from "react";
import { createPortal } from "react-dom";
import { api } from "../../api";
import type { ScheduledRuns } from "../../app/useScheduledRuns";
import { useT } from "../../i18n";
import type { BlocksView, Work } from "../../types";
import { placeMenu } from "../ui/menuPosition";
import { RunSwitch } from "./RunSwitch";
import { SessionBoard } from "./SessionBoard";
import type { WorkChoices } from "./WorkChoice";
import { WorkIcon } from "./WorkIcon";

/** What the board of an open conversation needs besides what that of a new one has. */
type OpenSession = {
  actions: {
    /** Opens a conversation that is only shown. */
    resumeSelected: () => Promise<string>;
    changeWork: (sessionId: string, work: string) => Promise<unknown>;
  };
  onError: (error: unknown) => void;
};

/** Beside the title of a conversation: what answers, which opens its board, and which run it is. */
export function SessionWork({ work, runs, choices, sessionId, ...session }: OpenSession & {
  work?: Work; runs: ScheduledRuns; choices: WorkChoices; sessionId: string | null;
}) {
  const tr = useT();
  const [open, setOpen] = useState(false);
  const button = useRef<HTMLButtonElement>(null);
  const close = useCallback((back: boolean) => { setOpen(false); if (back) button.current?.focus(); }, []);
  return <>
    {work && sessionId && <button ref={button} type="button" className="session-work" aria-expanded={open}
      aria-label={tr("web.board.of", { name: work.name })} data-tip={open ? undefined : tr("web.board.open_tip")}
      data-tip-pos="bottom" onClick={() => setOpen(!open)}>
      <WorkIcon work={work} /><span>{work.name}</span><CaretDown size={9} weight="bold" />
    </button>}
    {open && work && sessionId && <Floating anchor={button} onClose={close}>
      <OpenSessionBoard key={sessionId} work={work} choices={choices} sessionId={sessionId} {...session} /></Floating>}
    <RunSwitch runs={runs} />
  </>;
}

/** The board of a conversation that goes on. What is changed there counts from its next message on. */
function OpenSessionBoard({ work, choices, sessionId, actions, onError }: OpenSession & {
  sessionId: string; work: Work; choices: WorkChoices;
}) {
  const tr = useT();
  const [view, setView] = useState<BlocksView | null>(null);
  const live = useRef({ id: sessionId, actions, onError });
  Object.assign(live.current, { actions, onError });
  useEffect(() => {
    let current = true;
    const { id } = live.current;
    // One that is closed has no blocks until it is opened.
    const first = () => api.sessionBlocks(id).catch(async () => {
      live.current.id = await live.current.actions.resumeSelected();
      return api.sessionBlocks(live.current.id);
    });
    first().then((next) => { if (current) setView(next); }, (error) => live.current.onError(error));
    return () => { current = false; };
  }, []);
  const read = () => api.sessionBlocks(live.current.id);
  const run = (task: () => Promise<BlocksView>) => task().then(setView, (error) => {
    onError(error);
    read().then(setView, () => undefined);
  });
  const setWork = async (id: string) => { await actions.changeWork(live.current.id, id); return read(); };
  const base = view?.usual ?? work.blocks ?? [];
  return <SessionBoard {...choices} work={work} view={view} base={base} blocks={view?.chosen ?? base}
    note={tr("web.board.from_next")}
    onPick={(id) => run(() => setWork(id))}
    onMix={(mix) => run(async () => {
      if (mix && mix.work !== work.id) await setWork(mix.work);
      // At once; what the server says about it comes after.
      setView((now) => now && { ...now, chosen: mix?.blocks ?? now.usual ?? now.chosen });
      return api.setSessionBlocks(live.current.id, mix?.blocks ?? null);
    })}
    onSave={choices.onSave && (async (name, like, blocks) => {
      const made = await choices.onSave?.(name, like, blocks) ?? null;
      if (made) await run(() => setWork(made));
      return made;
    })} />;
}

function Floating({ anchor, onClose, children }: {
  anchor: RefObject<HTMLElement | null>; onClose: (back: boolean) => void; children: ReactNode;
}) {
  const box = useRef<HTMLDivElement>(null);
  const tr = useT();
  const [place, setPlace] = useState<{ left: number; top: number }>();
  useLayoutEffect(() => {
    if (!box.current || !anchor.current) return undefined;
    const put = () => {
      if (box.current && anchor.current) {
        setPlace(placeMenu(anchor.current.getBoundingClientRect(), box.current.getBoundingClientRect(), "start", "below"));
      }
    };
    put();
    // It grows once the blocks are known.
    const watch = new ResizeObserver(put);
    watch.observe(box.current);
    window.addEventListener("resize", put);
    return () => { watch.disconnect(); window.removeEventListener("resize", put); };
  }, [anchor]);
  useEffect(() => {
    const outside = (event: PointerEvent) => {
      const target = event.target as Node;
      if (!box.current?.contains(target) && !anchor.current?.contains(target)) onClose(false);
    };
    const escape = (event: KeyboardEvent) => {
      if (event.key !== "Escape" || event.target instanceof HTMLInputElement) return;
      event.preventDefault();
      event.stopPropagation();
      onClose(true);
    };
    window.addEventListener("pointerdown", outside, true);
    window.addEventListener("keydown", escape, true);
    return () => {
      window.removeEventListener("pointerdown", outside, true);
      window.removeEventListener("keydown", escape, true);
    };
  }, [anchor, onClose]);
  return createPortal(<div ref={box} className="board-floating" role="dialog" aria-label={tr("web.board.title")}
    style={place ?? { left: 0, top: 0, visibility: "hidden" }}>{children}</div>, document.body);
}
