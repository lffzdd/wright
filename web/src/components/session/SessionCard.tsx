import { useEffect, useRef, useState, type PointerEvent } from "react";
import { createPortal } from "react-dom";
import { useT } from "../../i18n";
import type { SessionSummary, Work } from "../../types";
import { BranchIcon } from "../ui/chromeIcons";
import { WorkIcon } from "../works/WorkIcon";
import { fullTime, sessionTitle } from "./session";
import { branchOf, inWorktree, ownWork } from "./sessionState";

const SHOW_MS = 500;
/** So soon after one card went, the next needs no wait. */
const WARM_MS = 300;
const WIDTH = 320;
/** Room kept under the top of a card, so that one of a low row stays on the page. */
const ROOM = 150;

type Spot = { id: string; left: number; top: number };

/** Which row of the list the pointer rests on. A finger cannot rest, so touch never opens a card. */
export function useSessionCard() {
  const [spot, setSpot] = useState<Spot | null>(null);
  const over = useRef<string | undefined>(undefined);
  const timer = useRef<number | undefined>(undefined);
  const hiddenAt = useRef(0);
  const shown = spot !== null;

  const hide = () => {
    window.clearTimeout(timer.current);
    if (shown) hiddenAt.current = Date.now();
    setSpot(null);
  };
  useEffect(() => () => window.clearTimeout(timer.current), []);
  useEffect(() => {
    if (!shown) return undefined;
    const close = () => setSpot(null);
    window.addEventListener("keydown", close);
    window.addEventListener("resize", close);
    return () => {
      window.removeEventListener("keydown", close);
      window.removeEventListener("resize", close);
    };
  }, [shown]);

  const onPointerOver = (event: PointerEvent<HTMLElement>) => {
    if (event.pointerType === "touch") return;
    const row = (event.target as Element).closest<HTMLElement>("[data-session]");
    const id = row?.dataset.session;
    if (id === over.current) return;
    over.current = id;
    window.clearTimeout(timer.current);
    if (!row || !id) {
      hide();
      return;
    }
    const list = event.currentTarget.getBoundingClientRect();
    const show = () => {
      if (!row.isConnected) return;
      setSpot({
        id,
        left: Math.max(8, Math.min(list.right + 8, window.innerWidth - WIDTH - 8)),
        top: Math.max(8, Math.min(row.getBoundingClientRect().top, window.innerHeight - ROOM)),
      });
    };
    if (shown || Date.now() - hiddenAt.current < WARM_MS) show();
    else timer.current = window.setTimeout(show, SHOW_MS);
  };
  const onPointerLeave = () => {
    over.current = undefined;
    hide();
  };
  return { spot, handlers: { onPointerOver, onPointerLeave, onPointerDown: hide, onScroll: hide } };
}

/** What a row of the list has no room for: the whole title, the branch, the preset and the exact time. */
export function SessionCard({ spot, session, work }: { spot: Spot; session: SessionSummary; work?: Work }) {
  const tr = useT();
  const branch = branchOf(session);
  const own = ownWork(session, work);
  const elsewhere = session.running_in;
  const time = fullTime(session.talked_at);
  return createPortal(<div className="session-card" role="tooltip" style={{ left: spot.left, top: spot.top }}>
    <strong>{sessionTitle(session, tr)}</strong>
    {branch && <span className="session-card-line"><BranchIcon size={12} /><span>{branch}</span>
      {inWorktree(session) && <em>{tr("web.sess.worktree")}</em>}</span>}
    {own && <span className="session-card-line"><WorkIcon work={own} /><span>{own.name}</span></span>}
    {elsewhere && <span>{tr("web.sess.elsewhere_detail", { interface: elsewhere.interface, pid: elsewhere.pid })}</span>}
    {time && <span>{time}</span>}
  </div>, document.body);
}
