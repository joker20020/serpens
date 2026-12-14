import { invoke } from "@serpens-app/api/core";
import { listen, type EventHandler } from "@serpens-app/api/event";

export type PermissionState = "granted" | "undecided" | "denied" | "unknown" | "unsupported";
export interface NotificationOptions {
  category: string;
  id: string;
  title: string;
  body?: string;
  icon?: string;
  action?: string;
}
export interface NotificationAction {
  category: string;
  id: string;
  action: string;
  requestId: string;
}
export interface NotificationClosed {
  category: string;
  id: string;
  reason: string;
}
export interface Result<T extends string> {
  state: T;
  code: string;
}

export function permissionStatus(category: string) {
  return invoke<Result<PermissionState>>("notifications.status", {category});
}

export async function isPermissionGranted(category: string): Promise<boolean> {
  return (await permissionStatus(category)).state === "granted";
}

/** Call from a user interaction. macOS can prompt. Windows and Linux query the available policy. */
export function requestPermission(category: string) {
  return invoke<Result<PermissionState>>("notifications.request", {category});
}

export function sendNotification(options: NotificationOptions) {
  const {category, id, title, body = "", icon = "", action = ""} = options;
  return invoke<Result<"submitted" | "denied" | "unsupported" | "failed">>(
    "notifications.send", {category, id, title, body, icon, action},
  );
}

export function cancelNotification(category: string, id: string) {
  return invoke<Result<"cancelled" | "failed">>("notifications.cancel", {category, id});
}

export function onAction(category: string, handler: EventHandler<NotificationAction>) {
  return listen<NotificationAction>("notifications.action", {category}, handler);
}

export function onClose(category: string, handler: EventHandler<NotificationClosed>) {
  return listen<NotificationClosed>("notifications.closed", {category}, handler);
}
