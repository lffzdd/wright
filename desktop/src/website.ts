import { app, session, type Session, type WebContents } from "electron";

/** Where websites in the panel keep their sign-ins, apart from the page of Wright. */
const PARTITION = "persist:browser";
const ALLOWED = new Set(["fullscreen", "clipboard-sanitized-write"]);
const WEB = /^https?:\/\//i;

function browserSession(): Session {
  const browser = session.fromPartition(PARTITION);
  // Electron allows everything that is not asked about: camera, location, notifications.
  browser.setPermissionRequestHandler((_contents, permission, answer) => answer(ALLOWED.has(permission)));
  browser.setPermissionCheckHandler((_contents, permission) => ALLOWED.has(permission));
  // Some sign-in pages turn away what does not look like a browser.
  browser.setUserAgent(app.userAgentFallback.replace(/ (Electron|wright-desktop|Wright)\/\S+/gi, ""));
  return browser;
}

/** Lets the page show websites, each as an ordinary page of a browser: no Node, no preload, no way to Wright. */
export function guardWebsites(page: WebContents): void {
  browserSession();
  page.on("will-attach-webview", (event, preferences, params) => {
    if (params.partition !== PARTITION || !WEB.test(params.src)) { event.preventDefault(); return; }
    delete preferences.preload;
    Object.assign(preferences, { nodeIntegration: false, contextIsolation: true, sandbox: true, webviewTag: false, webSecurity: true });
  });
  page.on("did-attach-webview", (_event, website) => {
    website.setWindowOpenHandler(({ url, disposition }) => {
      if (!WEB.test(url)) return { action: "deny" };
      // A window of its own is how sign-ins work: the page that opened it waits for its answer.
      if (disposition === "new-window") return { action: "allow", overrideBrowserWindowOptions: { width: 520, height: 680 } };
      void website.loadURL(url).catch(() => undefined);
      return { action: "deny" };
    });
    // It has no address bar, so its title says whose page it is.
    website.on("did-create-window", (popup) => {
      const name = () => { try { popup.setTitle(new URL(popup.webContents.getURL()).host); } catch { /* blank as yet */ } };
      popup.on("page-title-updated", (event) => { event.preventDefault(); name(); });
      popup.webContents.on("did-navigate", name);
    });
    website.on("will-navigate", (event) => { if (!WEB.test(event.url)) event.preventDefault(); });
  });
}
