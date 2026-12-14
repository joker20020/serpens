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
