import { app, BrowserWindow, nativeTheme, screen, session, shell } from "electron";
import { join } from "node:path";
import type { StartError } from "./backend.js";
import type { Bounds, Store } from "./store.js";
import { text } from "./texts.js";
import { guardWebsites } from "./website.js";

const SIZE = { width: 1360, height: 880 };
const LOG_SHOWN = 4_000;
/** What the page may use. Its own notifications stay off: the app tells the same, also without a window. */
const ALLOWED = new Set(["clipboard-sanitized-write", "clipboard-read", "media", "fullscreen"]);

const originOf = (url: string) => { try { return new URL(url).origin; } catch { return ""; } };

/** Keeps the window where it was, unless that screen is gone. */
function place(bounds: Bounds | undefined): Bounds {
  if (bounds?.x === undefined || bounds.y === undefined) return { ...SIZE, ...bounds };
  const { x, y, width, height } = bounds;
  const seen = screen.getAllDisplays().some(({ workArea: area }) => (
    x < area.x + area.width - 80 && x + width > area.x + 80 && y >= area.y - 20 && y < area.y + area.height - 40));
  return seen ? { x, y, width, height } : { width, height };
}

export function openOutside(url: string): void {
  if (/^(https?|mailto):/i.test(url)) void shell.openExternal(url);
}

export class MainWindow {
  private window: BrowserWindow | null = null;
  private address = "";
  private quitting = false;

  constructor(private readonly store: Store, private readonly root: string) {
    const guard = session.defaultSession;
    const ours = (url: string) => this.address !== "" && originOf(url) === originOf(this.address);
    guard.setPermissionRequestHandler((_contents, permission, answer, details) => {
      answer(ALLOWED.has(permission) && ours(details.requestingUrl));
    });
    guard.setPermissionCheckHandler((_contents, permission, origin) => ALLOWED.has(permission) && ours(origin));
  }

  get shown(): BrowserWindow | null { return this.window; }
  get focused(): boolean { return this.window?.isFocused() ?? false; }

  /** From now on closing means closing. */
  release(): void { this.quitting = true; }

  show(): void {
    const window = this.window ?? this.create();
    if (window.isMinimized()) window.restore();
    window.show();
    window.focus();
  }

  toggle(): void {
    if (this.focused) this.window?.hide();
    else this.show();
  }

  starting(): void { this.startPage({ starting: text("starting") }); }

  failed(error: StartError): void {
    this.startPage({
      failed: text("failed"), help: text("failed_help"), retry: text("retry"),
      output: (error.output.trim() || error.message).slice(-LOG_SHOWN),
    });
  }

  /** Shows the page. One that is shown already signs in again by itself, with what was typed still there. */
  load(url: string): void {
    this.address = url;
    void this.window?.loadURL(url);
  }

  /** Without an id, as for a reminder made outside every conversation, only the window comes up. */
  openSession(id: string): void {
    this.show();
    if (!id) return;
    const contents = this.window?.webContents;
    void contents?.executeJavaScript(`location.hash = ${JSON.stringify(`session=${encodeURIComponent(id)}`)}`);
  }

  private startPage(words: Record<string, string>): void {
    const window = this.window ?? this.create();
    void window.loadFile(join(this.root, "assets", "start.html"), { query: words });
  }

  private create(): BrowserWindow {
    const window = new BrowserWindow({
      ...place(this.store.get("bounds")), minWidth: 480, minHeight: 420, show: false, title: "Wright",
      backgroundColor: nativeTheme.shouldUseDarkColors ? "#161616" : "#f7f7f5",
      ...(process.platform === "darwin"
        ? { titleBarStyle: "hiddenInset" as const, trafficLightPosition: { x: 16, y: 18 } }
        : { icon: join(this.root, "assets", "icon.png") }),
      webPreferences: { preload: join(this.root, "dist", "preload.cjs"), sandbox: true, contextIsolation: true, spellcheck: false,
        webviewTag: true },
    });
    this.window = window;
    if (this.store.get("maximized")) window.maximize();
    window.once("ready-to-show", () => window.show());
    const { webContents } = window;
    guardWebsites(webContents);
    webContents.setWindowOpenHandler(({ url }) => { openOutside(url); return { action: "deny" }; });
    webContents.on("will-navigate", (event) => {
      if (originOf(event.url) === originOf(this.address)) return;
      event.preventDefault();
      openOutside(event.url);
    });
    const tellFullScreen = () => webContents.send("full-screen", window.isFullScreen());
    window.on("enter-full-screen", tellFullScreen);
    window.on("leave-full-screen", tellFullScreen);
    webContents.on("did-finish-load", tellFullScreen);
    webContents.on("render-process-gone", (_event, { reason }) => {
      if (reason !== "clean-exit" && this.address) this.load(this.address);
    });
    window.on("close", (event) => {
      this.store.set({ bounds: window.getNormalBounds(), maximized: window.isMaximized() });
      if (this.quitting) return;
      event.preventDefault();
      // Many desktops of Linux show no icon to bring it back with. The question about running work needs the window.
      if (process.platform === "linux") { app.quit(); return; }
      if (window.isFullScreen()) {
        window.once("leave-full-screen", () => window.hide());
        window.setFullScreen(false);
      } else window.hide();
    });
    window.on("closed", () => { this.window = null; });
    return window;
  }
}
