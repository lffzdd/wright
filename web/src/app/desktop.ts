/** What the window of the desktop app offers its page; absent in a browser. See `desktop/src/preload.ts`. */
type DesktopApp = {
  platform: string;
  pickFolder: () => Promise<string | null>;
  onFullScreen: (listen: (on: boolean) => void) => void;
};

declare global {
  interface Window { wrightDesktop?: DesktopApp }
}

export const desktopApp = (): DesktopApp | undefined => (typeof window === "undefined" ? undefined : window.wrightDesktop);

/** Has the page make room for the buttons of the window, and drag it by its top. */
export function fitDesktop(): void {
  const app = desktopApp();
  if (!app) return;
  const { dataset } = document.documentElement;
  dataset.desktop = app.platform;
  app.onFullScreen((on) => { dataset.fullScreen = String(on); });
}
