import { requireBridge, type EventFilter, type EventHandler, type UnlistenFn } from "./bridge.js";

export type { EventFilter, EventHandler, UnlistenFn } from "./bridge.js";

/** Subscribe to a scoped event and return its asynchronous unsubscribe function. */
export async function listen<T = unknown>(
  topic: string,
  filter: EventFilter,
  handler: EventHandler<T>,
): Promise<UnlistenFn> {
  const unsubscribe = await requireBridge().listen(topic, filter, handler);
  return async () => { await unsubscribe(); };
}

/** Handle the first matching event only. The returned function can cancel it earlier. */
export async function once<T = unknown>(
  topic: string,
  filter: EventFilter,
  handler: EventHandler<T>,
): Promise<UnlistenFn> {
  let active = true;
  let closing: Promise<void> | undefined;
  const stop = () => {
    active = false;
    return closing ??= registered.then(unlisten => unlisten());
  };
  const registered: Promise<UnlistenFn> = listen<T>(topic, filter, async payload => {
    if (!active) return;
    // Reserve the first delivery before awaiting the user's asynchronous handler.
    active = false;
    try {
      await handler(payload);
    } finally {
      await stop();
    }
  });
  await registered;
  return stop;
}

export interface ScopedEvent<T> {
  event: string;
  source: string;
  target: string;
  payload: T;
}

export const SystemEvent = {
  WINDOW_CREATED: "tauri://window-created", WINDOW_CLOSE_REQUESTED: "tauri://close-requested",
  WINDOW_DESTROYED: "tauri://destroyed", WEBVIEW_CREATED: "tauri://webview-created",
  WINDOW_RESIZED: "tauri://resize", WINDOW_MOVED: "tauri://move",
  WINDOW_SCALE_FACTOR_CHANGED: "tauri://scale-change", WINDOW_THEME_CHANGED: "tauri://theme-changed",
  WINDOW_FOCUS: "tauri://focus", WINDOW_BLUR: "tauri://blur",
  WINDOW_SUSPENDED: "tauri://suspended", WINDOW_RESUMED: "tauri://resumed",
  DRAG_ENTER: "tauri://drag-enter", DRAG_OVER: "tauri://drag-over",
  DRAG_DROP: "tauri://drag-drop", DRAG_LEAVE: "tauri://drag-leave",
} as const;

export function listenSystem<T = unknown>(event: string, handler: EventHandler<Omit<ScopedEvent<T>, "target">>) {
  return listen("serpens.system", {event: event.startsWith("tauri://") ? event : "tauri://" + event}, handler);
}

export function listenEvent<T = unknown>(event: string, handler: EventHandler<ScopedEvent<T>>) {
  return listen("serpens.event", {event}, handler);
}

export type EventTarget = string | {kind: "Window" | "Webview" | "WebviewWindow"; label: string};

export async function emitTo<T>(target: EventTarget, event: string, payload?: T): Promise<number> {
  const label = typeof target === "string" ? target : target.label;
  if (!/^[a-zA-Z][a-zA-Z0-9_.-]{0,95}$/.test(event) || event.startsWith("serpens.") ||
      !/^(?:\*|[a-zA-Z][a-zA-Z0-9_-]*)$/.test(label)) throw new Error("INVALID_ARGUMENT");
  return requireBridge().invoke<number>("serpens.event.emit", {route: event + "@" + label, body: {payload}});
}

export function emit<T>(event: string, payload?: T) {
  return emitTo("*", event, payload);
}
