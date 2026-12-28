import { app } from "electron";
import electronUpdater from "electron-updater";
import { execFile } from "node:child_process";
import { existsSync } from "node:fs";
import { join } from "node:path";
import { promisify } from "node:util";

/** macOS replaces only an app that is signed with a certificate, and only by one of the same signer. */
async function signed(): Promise<boolean> {
  const { stderr } = await promisify(execFile)("codesign", ["-dv", app.getPath("exe")]);
  return /^TeamIdentifier=(?!not set)/m.test(stderr);
}

async function canReplaceItself(): Promise<boolean> {
  if (!app.isPackaged || !existsSync(join(process.resourcesPath, "app-update.yml"))) return false;
  if (process.platform === "darwin") return signed().catch(() => false);
  return process.platform === "win32" || Boolean(process.env.APPIMAGE);
}

/** Downloads the newest version. Returns what puts it in place of this one and starts it; null where that is not possible. */
export async function downloadUpdate(): Promise<(() => void) | null> {
  if (!await canReplaceItself()) return null;
  const { autoUpdater } = electronUpdater;
  autoUpdater.autoDownload = false;
  autoUpdater.autoInstallOnAppQuit = false;
  const found = await autoUpdater.checkForUpdates();
  if (!found?.isUpdateAvailable) return null;
  await autoUpdater.downloadUpdate();
  return () => autoUpdater.quitAndInstall(true, true);
}
