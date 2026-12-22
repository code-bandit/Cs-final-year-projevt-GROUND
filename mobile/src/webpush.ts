// Web push for the home-screen web app (D-035): standard browser push, no Apple, Google or Expo account.
// iPhone: works from iOS 16.4 when GROUND is opened from the home screen ("Add to Home Screen" in Safari).

import { api, Language } from "./api";

export const WEB_BASE = "/app";

export function webPushSupported(): boolean {
  return typeof window !== "undefined" && "serviceWorker" in navigator && "PushManager" in window && "Notification" in window;
}

/** iPhones only allow web push for sites added to the home screen. */
export function needsHomeScreen(): boolean {
  if (typeof navigator === "undefined") return false;
  const ios = /iPhone|iPad|iPod/.test(navigator.userAgent);
  const standalone = (navigator as Navigator & { standalone?: boolean }).standalone === true ||
    (typeof window !== "undefined" && window.matchMedia?.("(display-mode: standalone)").matches);
  return ios && !standalone;
}

/** Must run from a tap: browsers only show the permission prompt in response to the user. */
export async function askPermission(): Promise<boolean> {
  if (!webPushSupported()) return false;
  if (Notification.permission === "granted") return true;
  return (await Notification.requestPermission()) === "granted";
}

function keyBytes(b64url: string): Uint8Array<ArrayBuffer> {
  const s = (b64url + "=".repeat((4 - (b64url.length % 4)) % 4)).replace(/-/g, "+").replace(/_/g, "/");
  const raw = atob(s);
  const out = new Uint8Array(new ArrayBuffer(raw.length));
  for (let i = 0; i < raw.length; i++) out[i] = raw.charCodeAt(i);
  return out;
}

async function registration(): Promise<ServiceWorkerRegistration> {
  const reg = await navigator.serviceWorker.register(`${WEB_BASE}/sw.js`, { scope: `${WEB_BASE}/` });
  await navigator.serviceWorker.ready;
  return reg;
}

/** Subscribe this browser and tell the server its area and language. Returns the endpoint, or null. */
export async function subscribeWeb(server: string, cellId: string, lang: Language): Promise<string | null> {
  if (!webPushSupported() || Notification.permission !== "granted") return null;
  const reg = await registration();
  let sub = await reg.pushManager.getSubscription();
  if (!sub) {
    const { publicKey } = await api.vapid(server);
    sub = await reg.pushManager.subscribe({ userVisibleOnly: true, applicationServerKey: keyBytes(publicKey) });
  }
  const j = sub.toJSON() as { endpoint: string; keys: { p256dh: string; auth: string } };
  await api.subscribeWeb(server, j.endpoint, j.keys, cellId, lang);
  return j.endpoint;
}

export async function unsubscribeWeb(server: string, endpoint: string | null): Promise<void> {
  if (webPushSupported()) {
    const reg = await navigator.serviceWorker.getRegistration(`${WEB_BASE}/`);
    const sub = await reg?.pushManager.getSubscription();
    await sub?.unsubscribe().catch(() => undefined);
  }
  if (endpoint) await api.unsubscribe(server, endpoint).catch(() => undefined);
}
