import { useEffect, useState } from "react";
import { Switch } from "../components/panels/capability";
import { confirmDialog } from "../components/ui/dialogs";
import { trapTabKey, useRestoreFocus } from "../components/ui/keyboard";
import { useT } from "../i18n";
import { encodeKey } from "./address";
import type { Access, Link } from "./link";
import { needsHomeScreen, notificationsOn, notificationsPossible, turnOffNotifications, turnOnNotifications } from "./push";

/** The switch for notifications; on an iPhone first the way to the home screen. */
function Notifications({ link, access }: { link: Link; access: Access }) {
  const tr = useT();
  const [on, setOn] = useState(false);
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState("");
  const [ready, setReady] = useState(false);
  const homeFirst = needsHomeScreen();
  const possible = !homeFirst && notificationsPossible();
  useEffect(() => { if (possible) notificationsOn().then(setOn, () => undefined); }, [possible]);

  const change = async (wanted: boolean) => {
    setBusy(true);
    setProblem("");
    try {
      if (wanted) {
        const allowed = await turnOnNotifications(link);
        setOn(allowed);
        if (!allowed) setProblem(tr("web.phone.notifications.denied"));
      } else {
        await turnOffNotifications(link);
        setOn(false);
      }
    } catch (error) {
      setProblem(error instanceof Error ? error.message : String(error));
    } finally {
      setBusy(false);
    }
  };
  /** The page on the home screen has a memory of its own, so its address carries a new code. */
  const prepare = async () => {
    setBusy(true);
    setProblem("");
    try {
      const { move } = await link.ask({ move: true }, (message) => message.move !== undefined);
      history.replaceState(null, "", `${location.pathname}#k=${encodeKey(access.computer)}&i=${move}`);
      setReady(true);
    } catch (error) {
      setProblem(error instanceof Error ? error.message : String(error));
    } finally {
      setBusy(false);
    }
  };
  if (homeFirst) return <div className="phone-row stack">
    <span className="settings-label">{tr("web.phone.notifications")}</span>
    <p className="hint">{tr(ready ? "web.phone.home.steps" : "web.phone.home.hint")}</p>
    {!ready && <button type="button" className="button outline" disabled={busy}
      onClick={() => { void prepare(); }}>{tr("web.phone.home.prepare")}</button>}
    {problem && <p className="form-error" role="alert">{problem}</p>}
  </div>;
  return <div className="phone-row">
    <div><span className="settings-label">{tr("web.phone.notifications")}</span>
      <p className="hint">{tr(possible ? "web.phone.notifications.hint" : "web.phone.notifications.none")}</p>
      {problem && <p className="form-error" role="alert">{problem}</p>}</div>
    {possible && <Switch label={tr("web.phone.notifications")} checked={on} disabled={busy}
      onChange={(wanted) => { void change(wanted); }} />}
  </div>;
}

/** What the settings are on the computer: this phone, whether it is notified, and leaving. */
export function AboutPhone({ link, access, close, leave }: {
  link: Link; access: Access; close: () => void; leave: () => void;
}) {
  const tr = useT();
  useRestoreFocus();
  const unpair = async () => {
    const sure = await confirmDialog({
      title: tr("web.phone.leave.confirm"), message: tr("web.phone.leave.note"), danger: true,
      confirmLabel: tr("web.phone.leave"),
    });
    if (sure) leave();
  };
  return <div className="small-dialog-backdrop"
    onPointerDown={(event) => { if (event.target === event.currentTarget) close(); }}>
    <section className="small-dialog phone-dialog" role="dialog" aria-modal="true" aria-labelledby="phone-dialog-title"
      onKeyDown={(event) => {
        if (event.key === "Escape") close();
        else trapTabKey(event.currentTarget, event);
      }}>
      <h2 id="phone-dialog-title">{link.computer?.computer}</h2>
      <Notifications link={link} access={access} />
      <p className="hint">{tr("web.phone.settings_there")}</p>
      <div className="small-dialog-actions">
        <button type="button" className="button revert" onClick={() => { void unpair(); }}>
          {tr("web.phone.leave")}</button>
        <button type="button" className="button primary" autoFocus onClick={close}>{tr("web.close")}</button>
      </div>
    </section>
  </div>;
}
