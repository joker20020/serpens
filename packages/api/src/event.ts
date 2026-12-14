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
