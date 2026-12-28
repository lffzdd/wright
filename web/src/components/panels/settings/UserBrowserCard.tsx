import { useEffect, useState } from "react";
import { useT } from "../../../i18n";
import { useCopyFeedback } from "../../../app/useCopyFeedback";
import type { PermissionRuleRow, UserBrowserView } from "../../../types";
import { confirmDialog } from "../../ui/dialogs";
import { Icon } from "../../ui/Icon";
import { useUserBrowser, type PermissionDefaultsState } from "./resources";
import type { Run } from "./useRuntimeSettings";

const WEBSITE = /^user_browser\((.+)\)$/;
const LOOK_AGAIN_MS = 2000;

/** The browser the user works in: connecting it, and the websites it is open for. */
export function UserBrowserCard({ run, permissions }: { run: Run; permissions: PermissionDefaultsState }) {
  const tr = useT();
  const browser = useUserBrowser(run);
  const view = browser.data?.available ? browser.data : null;
  const [tried, setTried] = useState(false);
  const waiting = Boolean(view?.browsers.length && !view.connected.length);
  const { reload } = browser;
  useEffect(() => {
    if (!waiting) return;
    // The extension is added in the browser's own page, which tells nobody.
    const timer = window.setInterval(reload, LOOK_AGAIN_MS);
    return () => window.clearInterval(timer);
  }, [waiting, reload]);
  if (!view) return null;

  const remove = async () => {
    const answer = await confirmDialog({
      title: tr("web.browser.remove_confirm"), message: tr("web.browser.remove_note"), danger: true,
    });
    if (answer) await browser.remove();
  };
  const sites = (permissions.data?.rules ?? []).filter((rule) => rule.effect === "allow" && WEBSITE.test(rule.text));
  return <div className="user-browser">
    <div className="settings-row srow">
      <div className="runtime-meta row-txt">
        <div className="row-t">{tr("web.browser.title")}</div>
        <p className="hint">{tr("web.browser.hint")}</p>
        {tried && !view.browsers.length && <p className="settings-problem" role="alert">{tr("web.browser.none_found")}</p>}
        {view.support && <p className="settings-problem">{view.support}</p>}
      </div>
      {view.browsers.length || view.connected.length
        ? <div className="user-browser-state">
          <span className={view.connected.length ? "is-connected" : ""} role="status">
            {view.connected.length ? tr("web.browser.connected", { names: view.connected.join(", ") }) : tr("web.browser.waiting")}
          </span>
          <button type="button" className="text-button" onClick={() => { void remove(); }}>{tr("web.browser.disconnect")}</button>
        </div>
        : <button type="button" className="button sbtn" 
          onClick={() => { void browser.setUp().then(() => setTried(true)); }}>{tr("web.browser.set_up")}</button>}
    </div>
    {waiting && <Steps view={view} />}
    {sites.map((rule) => <Site key={`${rule.scope}:${rule.id}`} rule={rule}
      onRevoke={() => { void permissions.removeRule(rule.scope, rule.id); }} />)}
  </div>;
}

function Steps({ view }: { view: UserBrowserView }) {
  const tr = useT();
  const { copied, copy } = useCopyFeedback();
  const label = tr(copied ? "web.copied" : "web.browser.copy");
  return <ol className="user-browser-steps">
    <li>{tr("web.browser.step_open", { names: view.browsers.join(", ") })}</li>
    <li>{tr("web.browser.step_load")}
      <span className="user-browser-folder"><code>{view.folder}</code>
        <button type="button" className="icon-button" aria-label={label} data-tip={label}
          onClick={() => { void copy(view.folder); }}><Icon name={copied ? "check" : "copy"} size={13} /></button></span>
    </li>
  </ol>;
}

function Site({ rule, onRevoke }: { rule: PermissionRuleRow; onRevoke: () => void }) {
  const tr = useT();
  const site = WEBSITE.exec(rule.text)?.[1] ?? rule.text;
  const label = tr("web.browser.revoke", { site });
  return <div className="settings-row srow user-browser-site">
    <div className="row-txt"><Icon name="globe" size={13} /><span>{site}</span>
      {rule.scope === "project" && <span className="hint">{tr("web.browser.in_project")}</span>}</div>
    <button type="button" className="icon-button" aria-label={label} data-tip={label} onClick={onRevoke}>
      <Icon name="x" size={13} /></button>
  </div>;
}
