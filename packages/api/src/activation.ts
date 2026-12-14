import { listen, type EventHandler, type UnlistenFn } from "./event.js";

export type ActivationKind = "file" | "url";

export interface Activation<K extends ActivationKind = ActivationKind> {
  requestId: string;
  kind: K;
  route: string;
  /** A local file path or the original URL. Treat all external values as untrusted. */
  value: string;
}

/** Subscribe to pending and subsequent launches for one declared route. */
export function onOpen<K extends ActivationKind>(
  kind: K, route: string, handler: EventHandler<Activation<K>>,
): Promise<UnlistenFn> {
  return listen<Activation<K>>(`serpens.activation.${kind}`, {route}, handler);
}
