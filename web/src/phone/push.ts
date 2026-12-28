import { decodeKey } from "./address";
import type { Link } from "./link";

/** On an iPhone notifications exist only for a page that was put on the home screen. */
export function notificationsPossible(): boolean {
  return "PushManager" in window && "Notification" in window && "serviceWorker" in navigator;
}

export function needsHomeScreen(agent = navigator.userAgent): boolean {
  const apple = /iPhone|iPad/.test(agent) || (/Macintosh/.test(agent) && navigator.maxTouchPoints > 1);
  return apple && !(navigator as { standalone?: boolean }).standalone;
}

async function subscription(): Promise<PushSubscription | null> {
  if (!notificationsPossible()) return null;
  return (await navigator.serviceWorker.ready).pushManager.getSubscription();
}

export async function notificationsOn(): Promise<boolean> {
  return Notification.permission === "granted" && await subscription() !== null;
}

/** Whether the computer may notify this phone from now on; false when the person or the system said no. */
export async function turnOnNotifications(link: Link): Promise<boolean> {
  if (await Notification.requestPermission() !== "granted" || !link.computer) return false;
  const { pushManager } = await navigator.serviceWorker.ready;
  const applicationServerKey = decodeKey(link.computer.push_key);
  const made = await pushManager.subscribe({ userVisibleOnly: true, applicationServerKey });
  const { push } = await link.ask({ push: made.toJSON() }, (message) => message.push !== undefined);
  return push === true;
}

export async function turnOffNotifications(link: Link): Promise<void> {
  await (await subscription())?.unsubscribe();
  link.tell({ push: null });
}
