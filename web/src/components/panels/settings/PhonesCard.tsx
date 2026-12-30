import { RowTip } from "./fields";
import { useEffect, useState } from "react";
import { copyText } from "../../../app/browser";
import { useT } from "../../../i18n";
import type { PhoneInvitation, RemoteView } from "../../../types";
import { api } from "../../../api";
import { confirmDialog } from "../../ui/dialogs";
import { trapTabKey, useRestoreFocus } from "../../ui/keyboard";
import { formatAgo } from "../../session/session";
import { Switch } from "../capability";
import { useRemote } from "./resources";
import type { Run } from "./useRuntimeSettings";

const POLL_MS = 1500;

function CodePicture({ rows, label }: { rows: string[]; label: string }) {
  const size = rows.length + 8;
  const squares = rows.flatMap((row, y) => [...row].map((dark, x) => (dark === "1" ? `M${x + 4} ${y + 4}h1v1h-1z` : "")));
  return <svg className="phone-code" viewBox={`0 0 ${size} ${size}`} role="img" aria-label={label} shapeRendering="crispEdges">
    <rect width={size} height={size} fill="#fff" /><path d={squares.join("")} fill="#000" />
  </svg>;
}

/** Shows a code until a phone used it. */
function PairDialog({ first, close }: { first: PhoneInvitation; close: () => void }) {
  const tr = useT();
  const [invitation, setInvitation] = useState(first);
  const [expired, setExpired] = useState(false);
  const [copied, setCopied] = useState(false);
  const [problem, setProblem] = useState("");
  useRestoreFocus();
  useEffect(() => {
    setExpired(false);
    const timer = window.setTimeout(() => setExpired(true), invitation.expires_at * 1000 - Date.now());
    return () => window.clearTimeout(timer);
  }, [invitation]);
  const renew = () => {
    api.invitePhone().then(setInvitation, (error: Error) => setProblem(error.message));
  };
  return <div className="small-dialog-backdrop"
    onPointerDown={(event) => { if (event.target === event.currentTarget) close(); }}>
    <section className="small-dialog phone-pair" role="dialog" aria-modal="true" aria-labelledby="phone-pair-title"
      onKeyDown={(event) => {
        if (event.key === "Escape") { event.stopPropagation(); close(); } else trapTabKey(event.currentTarget, event);
      }}>
      <h2 id="phone-pair-title">{tr("web.phones.scan")}</h2>
      {expired ? <p role="status">{tr("web.phones.expired")}</p>
        : <CodePicture rows={invitation.code} label={tr("web.phones.code")} />}
      {problem ? <p className="form-error" role="alert">{problem}</p> : <p>{tr("web.phones.scan.note")}</p>}
      <div className="small-dialog-actions">
        {expired ? <button type="button" className="button outline" onClick={renew}>{tr("web.phones.again")}</button>
          : <button type="button" className="button ghost" onClick={() => {
            copyText(invitation.url).then(() => setCopied(true)).catch(() => undefined);
          }}>{tr(copied ? "web.phones.copied" : "web.phones.copy")}</button>}
        <button type="button" className="button primary" autoFocus onClick={close}>{tr("web.close")}</button>
      </div>
    </section>
  </div>;
}

/** A line of text that is saved when it is left or confirmed. */
function TextRow({ label, hint, value, placeholder, secret, save }: {
  label: string; hint?: string; value: string; placeholder: string; secret?: boolean;
  save: (value: string) => Promise<boolean>;
}) {
  const [text, setText] = useState(value);
  // Not in an effect: that runs a moment later and would take back what was typed meanwhile.
  const [known, setKnown] = useState(value);
  if (known !== value) { setKnown(value); setText(value); }
  const commit = async () => {
    if (text === value) return;
    if (!await save(text) || secret) setText(value);
  };
  return <div className="settings-row srow">
    <div className="runtime-meta row-txt"><span className="settings-label row-t">{label}
      {hint && <RowTip text={hint} />}</span></div>
    <div className="row-ctl"><input type={secret ? "password" : "text"} aria-label={label}
      value={text} placeholder={placeholder} autoComplete="off" spellCheck={false}
      onChange={(event) => setText(event.target.value)} onBlur={() => { void commit(); }}
      onKeyDown={(event) => { if (event.key === "Enter") event.currentTarget.blur(); }} /></div>
  </div>;
}

function Phones({ view, remove }: { view: RemoteView; remove: (id: string) => Promise<boolean> }) {
  const tr = useT();
  const ask = async (device: RemoteView["devices"][number]) => {
    const sure = await confirmDialog({
      title: tr("web.phones.remove.confirm", { name: device.name }), message: tr("web.phones.remove.note"), danger: true,
    });
    if (sure) await remove(device.id);
  };
  return <>{view.devices.map((device) => <div key={device.id} className="settings-row srow">
    <div className="runtime-meta row-txt"><span className="settings-label row-t">{device.name}</span>
      <p className="hint">{[
        tr("web.phones.seen", { when: formatAgo(new Date(device.seen_at * 1000).toISOString()) }),
        device.notifications && tr("web.phones.notified"),
      ].filter(Boolean).join(" · ")}</p></div>
    <div className="row-ctl"><button type="button" className="button ghost sm" onClick={() => { void ask(device); }}
      aria-label={tr("web.remove", { name: device.name })}>{tr("web.phone.leave")}</button></div>
  </div>)}</>;
}

/** Reaching this console from a phone: the relay, pairing, and the phones that may. */
export function PhonesCard({ run }: { run: Run }) {
  const tr = useT();
  const remote = useRemote(run);
  const [invitation, setInvitation] = useState<{ made: PhoneInvitation; known: string[] } | null>(null);
  const view = remote.data;
  const { reload } = remote;
  const follow = Boolean(view?.enabled);
  useEffect(() => {
    if (!follow) return;
    const timer = window.setInterval(() => { if (!document.hidden) reload(); }, POLL_MS);
    return () => window.clearInterval(timer);
  }, [follow, reload]);
  if (!view?.devices) return null;

  const pair = async () => {
    const made = await run(() => api.invitePhone());
    if (made) setInvitation({ made, known: view.devices.map((device) => device.id) });
  };
  const paired = view.devices.some((device) => invitation && !invitation.known.includes(device.id));
  return <>
    <TextRow label={tr("web.phones.relay")} hint={tr("web.phones.relay.hint")} value={view.relay}
      placeholder="https://" save={(relay) => remote.change({ relay })} />
    <TextRow label={tr("web.phones.password")} value="" secret
      placeholder={tr(view.has_password ? "web.phones.password.set" : "web.phones.password.none")}
      save={(password) => remote.change({ password })} />
    <div className="settings-row srow">
      <div className="runtime-meta row-txt"><span className="settings-label row-t">{tr("web.phones.enabled")}</span>
        <p className="hint">{tr("web.phones.enabled.hint")}</p>
        {view.enabled && <p className={view.state === "failed" ? "settings-problem" : "hint"} role="status">
          {tr(`web.phones.state.${view.state}`, { problem: view.problem })}</p>}</div>
      <div className="row-ctl">
        {view.state === "connected" && <button type="button" className="button outline sm"
          onClick={() => { void pair(); }}>{tr("web.phones.pair")}</button>}
        <Switch label={tr("web.phones.enabled")} checked={view.enabled} disabled={!view.enabled && !view.relay}
          onChange={(enabled) => { void remote.change({ enabled }); }} />
      </div>
    </div>
    <Phones view={view} remove={remote.remove} />
    {invitation && !paired && <PairDialog first={invitation.made} close={() => setInvitation(null)} />}
  </>;
}
