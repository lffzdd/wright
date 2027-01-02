import { useContext, useEffect, useState, type ReactNode } from "react";
import { api } from "../../api";
import { WorksContext } from "../../app/useWorks";
import { useT } from "../../i18n";
import type { BlocksView, Interaction } from "../../types";
import { BlockIcon } from "../panels/settings/blocks/BlockIcon";
import { decidedBlocks, OfferContext } from "../timeline/offer";

const isTrial = (sessionId?: string) => Boolean(sessionId?.startsWith("trial-"));
const message = (reason: unknown) => reason instanceof Error ? reason.message : String(reason);

/** The suggested blocks. ``note``: what became of each; ``children``: what can be done about them. */
function OfferCard({ ids, callId, enter, note, error, children }: {
  ids: string[]; callId?: string; enter?: boolean; note?: (id: string) => string; error?: string; children?: ReactNode;
}) {
  const tr = useT();
  return <div className={`tl-indent${enter ? " enter" : ""}`} data-call-id={callId}>
    <section className="block-offer" aria-label={tr("web.offer.title")}>
      <ul>{ids.map((id) => <li key={id}>
        <span className="block-offer-icon"><BlockIcon id={id} size={15} /></span>
        <span className="block-offer-text">
          <b>{tr("web.offer.suggested", { name: tr(`web.block.${id}`) })}</b><span>{tr(`web.block.${id}.hint`)}</span></span>
        {note?.(id) && <span className="block-offer-note" role="status">{note(id)}</span>}
      </li>)}</ul>
      {children && <div className="block-offer-foot">{children}</div>}
      {error && <p className="form-error" role="alert">{error}</p>}
    </section>
  </div>;
}

/** The turn waits until the person decides, and goes on with the blocks or without them. */
export function BlockQuestion({ sessionId, interaction, respond }: {
  sessionId: string;
  interaction: Interaction;
  respond: (requestId: string, answer: unknown) => boolean | Promise<boolean>;
}) {
  const tr = useT();
  const ids = interaction.blocks ?? [];
  const offer = useOffer(ids, sessionId, true);
  const trial = isTrial(sessionId);
  const answer = async (said: "add" | "skip", forGood = false) => {
    if (forGood && !await offer.keep()) return;
    if (await respond(interaction.request_id, said) === false) throw new Error(tr("web.decision_failed"));
  };
  return <OfferCard ids={ids} callId={interaction.call_id} error={offer.error}>
    <button type="button" className="button primary" disabled={offer.busy}
      onClick={() => offer.run(() => answer("add", trial))}>{tr("web.offer.yes")}</button>
    <button type="button" className="button" disabled={offer.busy}
      onClick={() => offer.run(() => answer("skip"))}>{tr("web.offer.no")}</button>
    {!trial && <KeepButton offer={offer} onClick={() => offer.run(() => answer("add", true))} />}
    <Tokens count={offer.tokens} />
  </OfferCard>;
}

/** The record of a suggestion. One that nobody was there to decide can still be taken, which goes on in a new turn. */
export function BlockOffer({ ids, sessionId, callId, data, enter }: {
  ids: string[]; sessionId?: string; callId?: string; data?: unknown; enter?: boolean;
}) {
  const tr = useT();
  const { open, answers, running } = useContext(OfferContext);
  const decided = decidedBlocks(data);
  const undecided = !decided && open === callId;
  const offer = useOffer(ids, undecided ? sessionId : undefined, !running);
  const answer = decided ?? answers?.get(callId ?? "");
  const trial = isTrial(sessionId);
  const note = (id: string) => {
    if (undecided ? offer.added : decided?.includes(id)) return tr("web.offer.added");
    return answer && !answer.includes(id) ? tr("web.offer.declined") : "";
  };
  return <OfferCard ids={ids} callId={callId} enter={enter} note={note} error={offer.error}>
    {undecided && !offer.added && <>
      <button type="button" className="button primary" disabled={offer.busy || running}
        onClick={() => offer.run(() => offer.goOn(trial))}>{tr("web.offer.add")}</button>
      {!trial && <KeepButton offer={offer} disabled={running} onClick={() => offer.run(() => offer.goOn(true))} />}
      <Tokens count={offer.tokens} />
    </>}
  </OfferCard>;
}

function KeepButton({ offer, disabled, onClick }: { offer: Offer; disabled?: boolean; onClick: () => void }) {
  const tr = useT();
  if (!offer.work) return null;
  return <button type="button" className="button" disabled={offer.busy || disabled} data-tip={tr("web.offer.keep_help")}
    onClick={onClick}>{tr("web.offer.keep", { name: offer.work.name })}</button>;
}

function Tokens({ count }: { count: number }) {
  const tr = useT();
  if (!count) return null;
  return <span className="hint">{tr("web.blocks.tokens", { count: `+${count.toLocaleString()}` })}</span>;
}

type Offer = ReturnType<typeof useOffer>;

/** ``ready``: its blocks can be read now. */
function useOffer(ids: string[], sessionId: string | undefined, ready: boolean) {
  const tr = useT();
  const works = useContext(WorksContext);
  const { work: workId, wake } = useContext(OfferContext);
  const [view, setView] = useState<BlocksView | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  useEffect(() => {
    if (!sessionId || !ready) return undefined;
    let current = true;
    // A conversation that is closed has none until it is opened.
    api.sessionBlocks(sessionId).then((next) => { if (current) setView(next); }, () => undefined);
    return () => { current = false; };
  }, [sessionId, ready]);
  const work = workId ? works?.find(workId) : undefined;
  // One with a set of its own does not follow the work.
  // `on` leaves out what is not set up yet; taken from there it would be off once it is.
  const chosen = (of: BlocksView) => of.chosen ?? of.on;
  const now = (of: BlocksView) => of.own ? chosen(of) : work?.blocks ?? chosen(of);
  const withThem = (on: string[]) => [...on, ...ids.filter((id) => !on.includes(id))];
  const names = ids.map((id) => tr(`web.block.${id}`)).join(tr("web.tools.between"));
  /** Every conversation with the work has them from now on. */
  const keepIn = async (latest: BlocksView) => (
    !work || Boolean(await works?.save(work.id, { blocks: withThem(work.blocks ?? chosen(latest)) })));
  return {
    error, work, busy,
    tokens: (view?.blocks ?? []).filter(({ id }) => ids.includes(id)).reduce((sum, block) => sum + block.tokens, 0),
    added: view !== null && ids.every((id) => now(view).includes(id)),
    keep: async () => Boolean(sessionId) && keepIn(await api.sessionBlocks(sessionId!)),
    /** Puts them on, for good or for this conversation, and says so to the agent. */
    goOn: async (forGood: boolean) => {
      if (!sessionId) return;
      const session = await (wake?.(sessionId) ?? sessionId);
      const latest = await api.sessionBlocks(session);
      if (forGood && !await keepIn(latest)) return;
      if (!forGood || !work || latest.own) setView(await api.setSessionBlocks(session, withThem(chosen(latest))));
      const prompt = tr("web.offer.go_on", { names });
      await api.submitTurn(session, { command_id: crypto.randomUUID(), prompt, references: [], blocks_added: true });
    },
    run: (action: () => Promise<void>) => {
      setBusy(true);
      setError("");
      action().catch((reason: unknown) => setError(message(reason))).finally(() => setBusy(false));
    },
  };
}
