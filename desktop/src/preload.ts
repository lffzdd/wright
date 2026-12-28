import { contextBridge, ipcRenderer } from "electron";

/** All the page can ask of the app. The page works the same without it, in any browser. */
contextBridge.exposeInMainWorld("wrightDesktop", {
  platform: process.platform,
  pickFolder: (): Promise<string | null> => ipcRenderer.invoke("pick-folder") as Promise<string | null>,
  update: (page: string): Promise<string> => ipcRenderer.invoke("update", page) as Promise<string>,
  retry: (): void => ipcRenderer.send("retry"),
  onFullScreen: (listen: (on: boolean) => void): void => {
    ipcRenderer.on("full-screen", (_event, on: boolean) => listen(on));
  },
});
