import { Menu, nativeImage, Tray, type MenuItemConstructorOptions } from "electron";
import { join } from "node:path";
import { busy } from "./attention.js";
import type { RunningSession } from "./client.js";
import { text } from "./texts.js";

const TITLE_CHARS = 40;
const LISTED = 12;

function row(session: RunningSession, open: (id: string) => void): MenuItemConstructorOptions {
  const title = session.title || text("untitled");
  const short = title.length > TITLE_CHARS ? `${title.slice(0, TITLE_CHARS - 1)}…` : title;
  const state = session.state as "working" | "waiting" | "queued";
  return { label: `${short} — ${text(`state_${state}`)}`, click: () => open(session.session_id) };
}

/** The icon in the menu bar: what runs right now, and the way back to it. */
export class TrayIcon {
  private readonly tray: Tray;
  private shown = "";

  constructor(root: string, private readonly actions: { show: () => void; open: (id: string) => void; quit: () => void }) {
    const name = process.platform === "darwin" ? "trayTemplate.png" : "tray.png";
    this.tray = new Tray(nativeImage.createFromPath(join(root, "assets", name)));
    this.tray.setToolTip("Wright");
    if (process.platform === "win32") this.tray.on("click", actions.show);
    this.update([]);
  }

  update(sessions: RunningSession[]): void {
    const { show, open, quit } = this.actions;
    const rows = busy(sessions).slice(0, LISTED).map((session) => row(session, open));
    const items: MenuItemConstructorOptions[] = [
      { label: text("show"), click: show }, { type: "separator" },
      ...(rows.length ? rows : [{ label: text("nothing_runs"), enabled: false }]),
      { type: "separator" }, { label: text("quit"), click: quit },
    ];
    // An open menu closes when it is replaced.
    const now = JSON.stringify(items.map((item) => item.label));
    if (now === this.shown) return;
    this.shown = now;
    this.tray.setContextMenu(Menu.buildFromTemplate(items));
  }
}
