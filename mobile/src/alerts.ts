// Outlook alarms (D-033, D-034). In an installed build the phone registers for push: the server keeps an
// anonymous Expo push token, the chosen area and the language, and pushes alarms after each evening outlook.
// Where push is unavailable (Expo Go, no Firebase setup, no network at sign-up) the phone raises the same
// alarms itself as local notifications when it refreshes: on opening and in the background when the OS
// allows. The home-screen web app (D-035) uses standard web push instead. Imported once from index.ts so the
// background task is defined at global scope.

import AsyncStorage from "@react-native-async-storage/async-storage";
import Constants from "expo-constants";
import * as BackgroundTask from "expo-background-task";
import * as Notifications from "expo-notifications";
import { AndroidImportance, IosAuthorizationStatus } from "expo-notifications";
import * as TaskManager from "expo-task-manager";
import { Platform } from "react-native";
import { api, DEFAULT_API, Language } from "./api";
import { askPermission, subscribeWeb, unsubscribeWeb } from "./webpush";
import { Alert, alertsFor, alertText, forCell, Outlook } from "./outlook";

export const TASK = "ground-outlook-refresh";
const K = { server: "ground.server", lang: "ground.lang", cell: "ground.cell", told: "ground.told", on: "ground.alarms",
            push: "ground.push" };

export interface SavedCell { cellId: string; area: string }

export const settings = {
  async server() { return (await AsyncStorage.getItem(K.server)) ?? DEFAULT_API; },
  setServer: (v: string) => AsyncStorage.setItem(K.server, v),
  async lang(): Promise<Language> { return ((await AsyncStorage.getItem(K.lang)) as Language | null) ?? "en"; },
  setLang: (v: Language) => AsyncStorage.setItem(K.lang, v),
  async cell(): Promise<SavedCell | null> { const v = await AsyncStorage.getItem(K.cell); return v ? JSON.parse(v) : null; },
  setCell: (c: SavedCell) => AsyncStorage.setItem(K.cell, JSON.stringify(c)),
  async alarmsOn() { return (await AsyncStorage.getItem(K.on)) !== "off"; },
  setAlarmsOn: (on: boolean) => AsyncStorage.setItem(K.on, on ? "on" : "off"),
  pushToken: () => AsyncStorage.getItem(K.push),
};

/** Register (or update, or cancel) the push subscription to match the saved area, language and alarm switch.
 *  Returns "push" when the server will push alarms, "local" when the phone must raise them itself. */
export async function syncPush(): Promise<"push" | "local"> {
  const [server, lang, cell, on, old] = await Promise.all(
    [settings.server(), settings.lang(), settings.cell(), settings.alarmsOn(), settings.pushToken()]);
  if (!on || !cell) {
    if (Platform.OS === "web") await unsubscribeWeb(server, old);
    else if (old) await api.unsubscribe(server, old).catch(() => undefined);
    await AsyncStorage.removeItem(K.push);
    return "local";
  }
  if (Platform.OS === "web") {
    try {
      const endpoint = await subscribeWeb(server, cell.cellId, lang);
      if (endpoint) { await AsyncStorage.setItem(K.push, endpoint); return "push"; }
    } catch { /* unsupported browser, permission refused or server unreachable */ }
    await AsyncStorage.removeItem(K.push);
    return "local";
  }
  const projectId = Constants?.expoConfig?.extra?.eas?.projectId ?? Constants?.easConfig?.projectId;
  if (!projectId) { await AsyncStorage.removeItem(K.push); return "local"; }
  try {
    const token = (await Notifications.getExpoPushTokenAsync({ projectId })).data;
    await api.subscribe(server, token, cell.cellId, lang);
    await AsyncStorage.setItem(K.push, token);
    return "push";
  } catch {
    await AsyncStorage.removeItem(K.push);       // Expo Go on Android, no Firebase config, or server unreachable
    return "local";
  }
}

if (Platform.OS !== "web")
  Notifications.setNotificationHandler({
    handleNotification: async () => ({ shouldShowBanner: true, shouldShowList: true, shouldPlaySound: true, shouldSetBadge: false }),
  });

/** Channel (Android) and permission. Returns whether the phone may show alarms. */
export async function enableAlarms(): Promise<boolean> {
  if (Platform.OS === "web") return askPermission();          // call first in a tap handler (browser rule)
  if (Platform.OS === "android")
    await Notifications.setNotificationChannelAsync("outlook", {
      name: "Flood and heat outlook", importance: AndroidImportance.HIGH,
    });
  let p = await Notifications.getPermissionsAsync();
  if (!p.granted && p.canAskAgain) p = await Notifications.requestPermissionsAsync();
  const ok = p.granted || p.ios?.status === IosAuthorizationStatus.PROVISIONAL;
  if (ok) {
    try {
      if ((await BackgroundTask.getStatusAsync()) === BackgroundTask.BackgroundTaskStatus.Available)
        await BackgroundTask.registerTaskAsync(TASK, { minimumInterval: 60 });
    } catch { /* background refresh is a bonus: the app still refreshes when opened */ }
  }
  return ok;
}

/** Fetch the outlook, notify about changes for the saved area, remember what was told. */
export async function refreshAndNotify(): Promise<{ outlook: Outlook; alerts: Alert[] } | null> {
  const [server, lang, cell, on, pushed] = await Promise.all(
    [settings.server(), settings.lang(), settings.cell(), settings.alarmsOn(), settings.pushToken()]);
  const outlook = await api.outlook(server, lang);
  // With push the server raises the alarms; the web app has no local alarms.
  if (!cell || pushed || Platform.OS === "web") return { outlook, alerts: [] };
  const told: Record<string, string> = JSON.parse((await AsyncStorage.getItem(K.told)) ?? "{}");
  const alerts = alertsFor(forCell(outlook, cell.cellId), told, outlook.risk?.alertFrom ?? "moderate");
  if (on && alerts.length) {
    const perm = await Notifications.getPermissionsAsync();
    if (perm.granted || perm.ios?.status === IosAuthorizationStatus.PROVISIONAL)
      for (const a of alerts.slice(0, 4)) {                         // never a burst of more than four
        const { title, body } = alertText(lang, a, cell.area);
        await Notifications.scheduleNotificationAsync({ content: { title, body, data: { date: a.date } }, trigger: null });
      }
  }
  for (const a of alerts) told[a.key] = a.level;
  const keep = new Set(outlook.days.map((d) => d.date));               // forget days that are over
  for (const k of Object.keys(told)) if (!keep.has(k.split("|").pop()!)) delete told[k];
  await AsyncStorage.setItem(K.told, JSON.stringify(told));
  return { outlook, alerts };
}

if (Platform.OS !== "web")
  TaskManager.defineTask(TASK, async () => {
    try {
      await refreshAndNotify();
      return BackgroundTask.BackgroundTaskResult.Success;
    } catch {
      return BackgroundTask.BackgroundTaskResult.Failed;
    }
  });
