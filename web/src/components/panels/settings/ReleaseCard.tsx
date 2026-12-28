import { useState } from "react";
import { json } from "../../../api";
import { desktopApp } from "../../../app/desktop";
import { useT } from "../../../i18n";
import { LogoMark } from "../../ui/chromeIcons";
import { Icon } from "../../ui/Icon";
import { MarkdownContent } from "../../code/Markdown";
import { PanelNotice, noteOf, type Notice } from "../shared";

type Release = {
  current: string; latest: string | null; available: boolean; url: string | null; notes: string; previous: string;
  /** Whether this Wright is a part of the desktop app, which replaces itself. */
  in_app?: boolean;
};
const RELEASE = "/api/v1/settings/release";

/** The version that runs, a newer one with what changed, and the way back to the one before. */
export function ReleaseCard({ app }: { app?: { version: string; platform: string } }) {
  const tr = useT();
  const [state, setState] = useState<Release | null>(null);
  const [installed, setInstalled] = useState("");
  const [pageOpened, setPageOpened] = useState(false);
  const [notice, setNotice] = useState<Notice>({ tone: "idle", text: "" });
  const busy = notice.tone === "busy";

  const run = async (text: string, work: () => Promise<void>) => {
    setNotice({ tone: "busy", text });
    try {
      await work();
      setNotice({ tone: "idle", text: "" });
    } catch (error) {
      setNotice(noteOf(error));
    }
  };
  const check = () => run(tr("web.panel.loading"), async () => setState(await json<Release>(RELEASE)));
  // Taken care of by the app: it ends when the new version is ready, or shows where to get it.
  const updateApp = () => run(tr("web.release.installing"), async () => {
    if (await desktopApp()?.update(state?.url ?? "") === "page") setPageOpened(true);
  });
  const change = (way: "install" | "back") => run(tr("web.release.installing"), async () => {
    const { version } = await json<{ version: string }>(`${RELEASE}/${way}`, { method: "POST", body: "{}" });
    setInstalled(version);
  });

  const version = state?.current ?? app?.version;
  const meta = [version && `v${version}`, app?.platform].filter(Boolean).join(" · ");
  return <>
    <div className="settings-row srow about-card">
      <span className="logo" aria-hidden="true"><LogoMark size={20} /></span>
      <div className="row-txt">
        <strong className="ab-name">Wright</strong>
        <div className="ab-ver mono">
          {meta && <span>{meta}</span>}
          {meta && <span aria-hidden="true">·</span>}
          <a className="ab-repo" href="https://github.com/lffzdd/wright" target="_blank" rel="noreferrer">
            GitHub
          </a>
        </div>
      </div>
      <button type="button" className="button sbtn" onClick={() => void check()} disabled={busy}>
        <Icon name="retry" size={14} />{tr("web.settings.check_release")}
      </button>
    </div>
    <PanelNotice notice={notice} />
    {installed && <p className="about-release" role="status">
      <Icon name="check" size={14} />{tr("web.release.restart", { version: installed })}
    </p>}
    {pageOpened && <p className="about-release" role="status">{tr("web.release.page_opened")}</p>}
    {state && !installed && <ReleaseFound state={state} busy={busy}
      change={(way) => void (state.in_app && desktopApp() ? updateApp() : change(way))} />}
  </>;
}

function ReleaseFound({ state, busy, change }: { state: Release; busy: boolean; change: (way: "install" | "back") => void }) {
  const tr = useT();
  const known = state.available ? "web.settings.release_available" : "web.settings.release_current_latest";
  return <div className="about-found">
    <div className="about-release" role="status">
      <span className={state.available ? "ab-update" : "hint"}>
        {state.latest ? tr(known, { version: state.latest }) : tr("web.settings.no_release")}
      </span>
      {state.url && <a className="text-button" href={state.url} target="_blank" rel="noreferrer">
        {tr("web.settings.release_notes")} <Icon name="share" size={12} />
      </a>}
      <span className="about-actions">
        {state.previous && <button type="button" className="button sbtn" disabled={busy} onClick={() => change("back")}>
          {tr("web.release.back", { version: state.previous })}
        </button>}
        {state.available && <button type="button" className="button sbtn primary" disabled={busy}
          onClick={() => change("install")}>{tr("web.release.install")}</button>}
      </span>
    </div>
    {state.available && state.notes && <div className="about-notes"><MarkdownContent content={state.notes} breaks={false} /></div>}
  </div>;
}
