import { useContext, useEffect, useState } from "react";
import { api } from "../../api";
import { WorksContext } from "../../app/useWorks";
import { useT } from "../../i18n";
import type { BlocksView } from "../../types";
import { BlockIcon } from "../panels/settings/blocks/BlockIcon";
import { OfferContext } from "../timeline/offer";

const isTrial = (sessionId?: string) => Boolean(sessionId?.startsWith("trial-"));

/** What became of a suggestion, one line for those that were added and one for the others. */
function Outcome({ ids, added }: { ids: string[]; added: string[] }) {
  const tr = useT();
  const line = (some: string[], done: boolean) => some.length > 0 && <p className="block-outcome" role="status">
    <span className="block-outcome-state">{tr(done ? "web.offer.added" : "web.offer.declined")}</span>
    {some.map((id) => <span key={id} className="block-outcome-name" title={tr(`web.block.${id}.hint`)}>
      <BlockIcon id={id} size={13} />{tr(`web.block.${id}`)}</span>)}
  </p>;
  return <>{line(added, true)}{line(ids.filter((id) => !added.includes(id)), false)}</>;
}

/** The agent lacks a block for what was asked: add it here, and it goes on. Then one line tells what came of it. */
export function BlockOffer({ ids, sessionId, callId, enter }: {
  ids: string[]; sessionId?: string; callId?: string; enter?: boolean;
}) {
  const tr = useT();
  const offer = useOffer(ids, sessionId);
  const { work, added } = offer;
  const { open, answers } = useContext(OfferContext);
  const waits = open === callId && !added;
  const answer = answers?.get(callId ?? "") ?? (open === callId && added ? ids : undefined);
  const trial = isTrial(sessionId);
  if (answer) return <div className="tl-indent" data-call-id={callId}><Outcome ids={ids} added={answer} /></div>;
  return <div className={`tl-indent${enter ? " enter" : ""}`} data-call-id={callId}>
    <section className="block-offer" aria-label={tr("web.offer.title")}>
      <ul>{ids.map((id) => <li key={id}>
        <span className="block-offer-icon"><BlockIcon id={id} size={15} /></span>
        <span className="block-offer-text"><b>{tr(`web.block.${id}`)}</b><span>{tr(`web.block.${id}.hint`)}</span></span>
      </li>)}</ul>
      {waits && <div className="block-offer-foot">
        <button type="button" className="button primary" disabled={offer.busy}
          onClick={() => offer.add(trial)}>{tr("web.offer.add")}</button>
        {work && !trial && <button type="button" className="button" disabled={offer.busy}
          data-tip={tr("web.offer.keep_help")}
          onClick={() => offer.add(true)}>{tr("web.offer.keep", { name: work.name })}</button>}
        {offer.tokens > 0 && <span className="hint">
          {tr("web.blocks.tokens", { count: `+${offer.tokens.toLocaleString()}` })}</span>}
      </div>}
      {offer.error && <p className="form-error" role="alert">{offer.error}</p>}
    </section>
  </div>;
}

function useOffer(ids: string[], sessionId?: string) {
  const tr = useT();
  const works = useContext(WorksContext);
  const { running, work: workId, wake } = useContext(OfferContext);
  const [view, setView] = useState<BlocksView | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  useEffect(() => {
    if (!sessionId || running) return undefined;
    let current = true;
    // A conversation that is closed has none until it is opened.
    api.sessionBlocks(sessionId).then((next) => { if (current) setView(next); }, () => undefined);
    return () => { current = false; };
  }, [sessionId, running]);
  const work = workId ? works?.find(workId) : undefined;
  // One with a set of its own does not follow the work.
  // `on` leaves out what is not set up yet; taken from there it would be off once it is.
  const chosen = (of: BlocksView) => of.chosen ?? of.on;
  const now = (of: BlocksView) => of.own ? chosen(of) : work?.blocks ?? chosen(of);
  const withThem = (on: string[]) => [...on, ...ids.filter((id) => !on.includes(id))];
  const names = ids.map((id) => tr(`web.block.${id}`)).join(tr("web.tools.between"));

  const put = async (forGood: boolean) => {
    if (!sessionId) return;
    const session = await (wake?.(sessionId) ?? sessionId);
    const latest = await api.sessionBlocks(session);
    const kept = forGood ? work : undefined;
    if (kept && !await works?.save(kept.id, { blocks: withThem(kept.blocks ?? chosen(latest)) })) return;
    if (!kept || latest.own) setView(await api.setSessionBlocks(session, withThem(chosen(latest))));
    const prompt = tr("web.offer.go_on", { names });
    await api.submitTurn(session, { command_id: crypto.randomUUID(), prompt, references: [], blocks_added: true });
  };
  return {
    error, work,
    busy: busy || running,
    tokens: (view?.blocks ?? []).filter(({ id }) => ids.includes(id)).reduce((sum, block) => sum + block.tokens, 0),
    added: view !== null && ids.every((id) => now(view).includes(id)),
    /** For this conversation, or for every one that the work has from now on. */
    add: (forGood: boolean) => {
      setBusy(true);
      setError("");
      put(forGood)
        .catch((reason: unknown) => setError(reason instanceof Error ? reason.message : String(reason)))
        .finally(() => setBusy(false));
    },
  };
}
