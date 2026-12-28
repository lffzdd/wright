import type { Link } from "./link";

const PATIENCE_MS = 3000;

/** Starts the page's worker, which passes on the pictures the page shows, and waits until it does. */
export async function startWorker(link: Link): Promise<void> {
  if (!("serviceWorker" in navigator)) return;
  navigator.serviceWorker.addEventListener("message", (event: MessageEvent) => {
    const said = event.data as { type?: string; path?: string; session?: string };
    if (said.type === "wright-fetch" && said.path) void answer(link, said.path, event.ports[0]);
    if (said.type === "wright-show" && said.session) location.hash = `session=${encodeURIComponent(said.session)}`;
  });
  navigator.serviceWorker.startMessages();
  await navigator.serviceWorker.register("worker.js");
  if (navigator.serviceWorker.controller) return;
  await new Promise<void>((resolve) => {
    navigator.serviceWorker.addEventListener("controllerchange", () => resolve(), { once: true });
    window.setTimeout(resolve, PATIENCE_MS);
  });
}

async function answer(link: Link, path: string, port: MessagePort): Promise<void> {
  try {
    const response = await link.request(path);
    const body = await response.arrayBuffer();
    const type = response.headers.get("content-type") ?? "";
    port.postMessage({ status: response.status, type, body: body.byteLength ? body : null }, [body]);
  } catch {
    port.postMessage(null);
  }
}
