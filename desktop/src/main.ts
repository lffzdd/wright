import { app, dialog, globalShortcut, ipcMain, Notification } from "electron";
import { statSync } from "node:fs";
import { homedir } from "node:os";
import { join } from "node:path";
import { Attention, waiting, wouldStop } from "./attention.js";
import { anyPort, Backend, portFree, type StartError } from "./backend.js";
import { Client, type Notice } from "./client.js";
import { terminalEnvironment } from "./environment.js";
import { setMenu } from "./menu.js";
import { wrightCommand } from "./runtime.js";
import { Store } from "./store.js";
import { setLanguage, text } from "./texts.js";
import { TrayIcon } from "./tray.js";
import { downloadUpdate } from "./update.js";
import { MainWindow, openOutside } from "./window.js";

const SHORTCUT = "Control+Alt+W";
const root = app.getAppPath();
if (process.env.WRIGHT_DESKTOP_DATA) app.setPath("userData", process.env.WRIGHT_DESKTOP_DATA);

if (app.requestSingleInstanceLock()) run();
else app.quit();

function run(): void {
  const store = new Store(join(app.getPath("userData"), "desktop.json"));
  let window: MainWindow;
  let tray: TrayIcon | undefined;
  let client: Client | null = null;
  let leaving: "asking" | "ending" | null = null;
  /** Folders dropped on the icon before Wright was ready. */
  let asked: string | undefined;
  /** Kept, or the system takes them away together with their click. */
  const told = new Set<Notification>();

  const backend = new Backend({
    command: () => wrightCommand(process.resourcesPath, app.isPackaged ? null : join(root, "..")),
    environment: terminalEnvironment, port: usualPort, cwd: homedir(),
  });
  const attention = new Attention();

  async function usualPort(): Promise<number> {
    const known = store.get("port");
    if (known && await portFree(known)) return known;
    const port = await anyPort();
    store.set({ port });
    return port;
  }

  function ready(url: string): void {
    client = new Client(url);
    window.load(url);
    attention.follow(client);
  }

  async function start(workspace?: string): Promise<void> {
    window.starting();
    try {
      const started = await backend.start(workspace);
      if (started.kind === "ready") { ready(started.url); return; }
      const folder = await pickFolder(text("first_folder"));
      if (folder) await start(folder);
      else app.quit();
    } catch (error) { window.failed(error as StartError); }
  }

  async function pickFolder(message?: string): Promise<string | null> {
    const options = { properties: ["openDirectory" as const, "createDirectory" as const], message, title: message, buttonLabel: text("open") };
    const over = window.shown;
    const { filePaths } = await (over ? dialog.showOpenDialog(over, options) : dialog.showOpenDialog(options));
    return filePaths[0] ?? null;
  }

  async function openFolder(path?: string | null): Promise<void> {
    const folder = path ?? await pickFolder();
    if (!folder) return;
    if (!client) { asked = folder; return; }
    try {
      await client.openFolder(folder);
      window.show();
      window.shown?.webContents.reload();
    } catch (error) {
      dialog.showErrorBox(text("folder_failed"), error instanceof Error ? error.message : String(error));
    }
  }

  function dropped(path: string): void {
    try { if (statSync(path).isDirectory()) void openFolder(path); } catch { /* it is gone */ }
  }

  function tell(notice: Notice): void {
    if (window.focused || store.get("notifications") === false || !Notification.isSupported()) return;
    const shown = new Notification({ title: notice.title, body: notice.body });
    told.add(shown);
    shown.on("click", () => { told.delete(shown); window.openSession(notice.session); });
    shown.on("close", () => told.delete(shown));
    shown.show();
  }

  function bindShortcut(): void {
    globalShortcut.unregisterAll();
    if (store.get("shortcut") !== false) globalShortcut.register(SHORTCUT, () => window.toggle());
  }

  function menus(): void {
    setMenu({
      openFolder: () => { void openFolder(); },
      notifications: { on: store.get("notifications") !== false, set: (notifications) => store.set({ notifications }) },
      shortcut: { on: store.get("shortcut") !== false, keys: SHORTCUT, set: (shortcut) => { store.set({ shortcut }); bindShortcut(); } },
    });
  }

  function speak(language: string): void {
    if (language === store.get("language")) return;
    store.set({ language });
    setLanguage(language);
    menus();
  }

  /** Installs the new version and starts it; otherwise shows the page to download it from. */
  async function update(page: string): Promise<"restart" | "page"> {
    const install = await downloadUpdate().catch(() => null);
    if (!install) { openOutside(page); return "page"; }
    leaving = "asking";
    const goes = await settle().catch(() => true);
    leaving = goes ? "ending" : null;
    if (goes) {
      attention.stop();
      window.release();
      install();
    }
    return "restart";
  }

  /** Asks what to do with the work that would stop. False when the person stays. */
  async function settle(): Promise<boolean> {
    await attention.look();
    const running = backend.owned ? wouldStop(attention.sessions).length : 0;
    if (running === 0) { await backend.end(); return true; }
    // On Windows Wright cannot go on without the program that started it.
    const canLeave = process.platform !== "win32";
    const buttons = [...(canLeave ? [text("go_on")] : []), text("stop"), text("cancel")];
    window.show();
    const { response } = await dialog.showMessageBox({
      type: "question", message: text("quit_working", { count: running }),
      detail: text(canLeave ? "quit_detail" : "quit_detail_stop"),
      buttons, defaultId: 0, cancelId: buttons.length - 1, noLink: true,
    });
    if (response === buttons.length - 1) return false;
    if (canLeave && response === 0) await backend.leave();
    else await backend.end();
    return true;
  }

  backend.on("ready", ready);
  backend.on("failed", (error) => { client = null; attention.stop(); window.failed(error); });
  attention.on("silent", () => {
    if (leaving) return;
    // One of our own that hangs may answer again; when it ends, the backend says so.
    if (!backend.owned) backend.restart();
    else if (client) attention.follow(client);
  });
  attention.on("notice", tell);
  attention.on("look", ({ sessions, language }) => {
    speak(language);
    const count = waiting(sessions);
    if (process.platform === "darwin") app.dock?.setBadge(count ? String(count) : "");
    else app.setBadgeCount(count);
    tray?.update(sessions);
    if (asked) {
      const folder = asked;
      asked = undefined;
      void openFolder(folder);
    }
  });

  ipcMain.handle("pick-folder", () => pickFolder());
  ipcMain.handle("update", (_event, page: string) => update(page));
  ipcMain.on("retry", () => { void start(); });
  app.on("second-instance", () => window.show());
  app.on("activate", () => window.show());
  app.on("open-file", (event, path) => { event.preventDefault(); dropped(path); });
  app.on("window-all-closed", () => { if (process.platform !== "darwin") app.quit(); });
  app.on("before-quit", (event) => {
    if (leaving === "ending") return;
    event.preventDefault();
    if (leaving) return;
    leaving = "asking";
    settle().then((goes) => {
      leaving = goes ? "ending" : null;
      if (!goes) return;
      attention.stop();
      window.release();
      app.quit();
    }).catch(() => { leaving = "ending"; app.exit(1); });
  });

  void app.whenReady().then(() => {
    setLanguage(store.get("language") ?? app.getLocale());
    window = new MainWindow(store, root, () => process.platform === "darwin");
    tray = new TrayIcon(root, {
      show: () => window.show(), open: (id) => window.openSession(id), quit: () => app.quit(),
    });
    menus();
    bindShortcut();
    return start();
  });
}
