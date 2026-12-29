import { Menu, type MenuItemConstructorOptions } from "electron";
import { openOutside } from "./window.js";
import { text } from "./texts.js";

export type MenuActions = {
  openFolder: () => void;
  notifications: { on: boolean; set: (on: boolean) => void };
  shortcut: { on: boolean; keys: string; set: (on: boolean) => void };
};

const DOCUMENTATION = "https://github.com/lffzdd/wright/tree/main/docs";

/** Only what the page does not have a key for: the keys of the page stay with the page. */
export function setMenu(actions: MenuActions): void {
  const mac = process.platform === "darwin";
  const settings: MenuItemConstructorOptions[] = [
    { label: text("notifications"), type: "checkbox", checked: actions.notifications.on,
      click: (item) => actions.notifications.set(item.checked) },
    { label: `${text("global_shortcut")} (${mac ? actions.shortcut.keys.replace("Control+Alt+", "⌃⌥") : actions.shortcut.keys})`,
      type: "checkbox", checked: actions.shortcut.on, click: (item) => actions.shortcut.set(item.checked) },
  ];
  const app: MenuItemConstructorOptions = { role: "appMenu", submenu: [
    { role: "about" }, { type: "separator" }, ...settings, { type: "separator" }, { role: "services" },
    { type: "separator" }, { role: "hide" }, { role: "hideOthers" }, { role: "unhide" }, { type: "separator" },
    { role: "quit", label: text("quit") },
  ] };
  const file: MenuItemConstructorOptions = { label: text("file"), submenu: [
    { label: text("open_folder"), accelerator: "CommandOrControl+O", click: actions.openFolder },
    ...(mac ? [] : [{ type: "separator" as const }, ...settings]),
    { type: "separator" }, mac ? { role: "close" } : { role: "quit", label: text("quit") },
  ] };
  Menu.setApplicationMenu(Menu.buildFromTemplate([
    ...(mac ? [app] : []), file,
    { role: "editMenu", label: text("edit") },
    { label: text("view"), submenu: [
      { role: "reload" }, { role: "toggleDevTools" }, { type: "separator" },
      { role: "resetZoom" }, { role: "zoomIn" }, { role: "zoomOut" }, { type: "separator" }, { role: "togglefullscreen" },
    ] },
    { role: "windowMenu", label: text("window") },
    { role: "help", label: text("help"), submenu: [
      { label: text("documentation"), click: () => openOutside(DOCUMENTATION) },
    ] },
  ]));
}
