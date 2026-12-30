import { RowTip } from "./fields";
import { useT } from "../../../i18n";
import { confirmDialog } from "../../ui/dialogs";
import { Switch } from "../capability";
import { useBackground } from "./resources";
import type { Run } from "./useRuntimeSettings";

/** The console that goes on without a terminal, and whether the system starts it. */
export function BackgroundCard({ run }: { run: Run }) {
  const tr = useT();
  const background = useBackground(run);
  const view = background.data?.available ? background.data : null;
  if (!view) return null;

  const setRunning = async (running: boolean) => {
    if (!running) {
      const message = tr(view.serves_this_page ? "web.background.stop_here" : "web.background.stop_note");
      if (!await confirmDialog({ title: tr("web.background.stop_confirm"), message, danger: true })) return;
    }
    await background.change({ running });
  };
  return <>
    <div className="settings-row srow">
      <div className="runtime-meta row-txt">
        <span className="settings-label row-t">{tr("web.background.running")}
          <RowTip text={tr("web.background.running.hint")} /></span>
      </div>
      <div className="row-ctl"><Switch label={tr("web.background.running")} checked={view.running}
        onChange={(running) => { void setRunning(running); }} /></div>
    </div>
    <div className="settings-row srow">
      <div className="runtime-meta row-txt"><span className="settings-label row-t">{tr("web.background.at_login")}</span></div>
      <div className="row-ctl"><Switch label={tr("web.background.at_login")} checked={view.at_login}
        onChange={(at_login) => { void background.change({ at_login }); }} /></div>
    </div>
  </>;
}
