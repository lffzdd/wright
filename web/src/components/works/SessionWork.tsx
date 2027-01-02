import { CaretDown } from "@phosphor-icons/react";
import { useCallback, useContext, useEffect, useLayoutEffect, useRef, useState, type ReactNode, type RefObject } from "react";
import { createPortal } from "react-dom";
import { api } from "../../api";
import { WorksContext } from "../../app/useWorks";
import { useT } from "../../i18n";
import type { BlocksView, SessionSummary, Work } from "../../types";
import { placeMenu } from "../ui/menuPosition";
import { SessionBoard } from "./SessionBoard";
import type { WorkChoices } from "./WorkChoice";
import { brickOf, fromBoard, isWork } from "./workBricks";
import { WorkIcon } from "./WorkIcon";

/** What the board of an open conversation needs besides what that of a new one has. */
type OpenSession = {
  actions: {
    /** Opens a conversation that is only shown. */
    resumeSelected: () => Promise<string>;
    changeWork: (sessionId: string, work: string) => Promise<unknown>;
    changeBlocks: (sessionId: string, blocks: string[] | null, works: string[]) => Promise<BlocksView>;
  };
  onError: (error: unknown) => void;
};

/** The preset of a conversation, and what its board needs. */
export type SessionPreset = OpenSession & {
  session: Pick<SessionSummary, "session_id" | "work" | "blocks" | "works"> | null;
  find: (id?: string) => Work | undefined;
  choices: WorkChoices;
};

/** What answers in a conversation, beside its title. It opens the board over the conversation. */
export function SessionWork(preset: SessionPreset) {
  const alone = useState(false);
  // What a block in the conversation is leads here too.
  const [shown, setShown] = useContext(WorksContext)?.board ?? alone;
  const button = useRef<HTMLButtonElement>(null);
  const close = useCallback((back: boolean) => { setShown(false); if (back) button.current?.focus(); }, [setShown]);
  return <>
    <PresetButton ref={button} preset={preset} shown={shown} onToggle={() => setShown(!shown)} />
    {shown && <Floating anchor={button} onClose={close}><PresetBoard preset={preset} /></Floating>}
  </>;
}

/** Names the preset, and says whether the conversation has blocks of its own. */
export function PresetButton({ ref, preset: { session, find }, shown, onToggle }: {
  ref?: RefObject<HTMLButtonElement | null>; preset: SessionPreset; shown: boolean; onToggle: () => void;
}) {
  const tr = useT();
  const work = session && find(session.work);
  if (!work) return null;
  const own = session.blocks;
  const mark = own && tr(own.length ? "web.board.own" : "web.board.bare");
  return <button ref={ref} type="button" className="session-work" aria-expanded={shown}
    data-changed={Boolean(own) || undefined} aria-label={tr("web.board.of", { name: work.name })}
    data-tip={shown ? undefined : tr("web.board.open_tip")} data-tip-pos="bottom" onClick={onToggle}>
    <WorkIcon work={work} /><span>{work.name}{mark && ` · ${mark}`}</span><CaretDown size={9} weight="bold" />
  </button>;
}

/** The board of an open conversation. */
export function PresetBoard({ preset: { session, find, ...open }, ...place }: BoardPlace & { preset: SessionPreset }) {
  const work = session && find(session.work);
  return work && <OpenSessionBoard key={session.session_id} work={work} sessionId={session.session_id}
    own={session.blocks} called={session.works} {...open} {...place} />;
}

type BoardPlace = {
  /** In the side panel, which is narrow and tells itself what a request holds. */
  compact?: boolean;
  /** Before something is put on or taken off. */
  onChange?: () => void;
};

/** The board of a conversation that goes on. What is changed there counts from its next message on. */
function OpenSessionBoard({
  work, choices, sessionId, own, called, actions, onError, compact, onChange,
}: OpenSession & BoardPlace & {
  own?: string[] | null;
  called?: string[];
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
  const changing = useRef(0);
  const run = (task: () => Promise<BlocksView>) => {
    onChange?.();
    changing.current += 1;
    return task().then(setView, (error) => {
      onError(error);
      read().then(setView, () => undefined);
    }).finally(() => { changing.current -= 1; });
  };
  // Changed elsewhere, such as from a suggestion in the conversation.
  const now = `${work.id}:${own?.join() ?? "-"}:${called?.join() ?? ""}`;
  const shown = useRef(now);
  useEffect(() => {
    if (shown.current === now) return;
    shown.current = now;
    if (!changing.current) api.sessionBlocks(live.current.id).then(setView, () => undefined);
  }, [now]);
  const setWork = async (id: string) => { await actions.changeWork(live.current.id, id); return read(); };
  const base = [...view?.usual ?? work.blocks ?? [], ...work.works.map(brickOf)];
  const on = view?.chosen ? [...view.chosen, ...(view.works ?? work.works).map(brickOf)] : base;
  return <SessionBoard {...choices} work={work} view={view} base={base} blocks={on}
    compact={compact} note={tr("web.board.from_next")}
    onPick={(id) => run(() => setWork(id))}
    onMix={(mix) => run(async () => {
      if (mix && mix.work !== work.id) await setWork(mix.work);
      // At once; what the server says about it comes after.
      const next = fromBoard([], mix?.blocks ?? base);
      setView((now) => now && { ...now, chosen: next.blocks, works: next.works });
      // Only the presets differ: the blocks keep following those of its own one.
      const same = !mix || ![...mix.added, ...mix.removed].some((id) => !isWork(id));
      return actions.changeBlocks(live.current.id, same ? null : next.blocks, next.works);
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
