export interface InvokeOptions {
  /** Abort an outstanding command, including one waiting for the desktop handshake. */
  signal?: AbortSignal;
  /** Timeout in milliseconds. Defaults to the project's runtime.request_timeout_ms. */
  timeoutMs?: number;
}

export type UnlistenFn = () => Promise<void>;
export type EventHandler<T> = (payload: T) => void | Promise<void>;
export type EventFilter = Record<string, string>;

interface DesktopBridge {
  convertFileSrc?(name: string): string;
  invoke<T>(command: string, args: object, options?: InvokeOptions): Promise<T>;
  listen<T>(topic: string, filter: EventFilter, handler: EventHandler<T>): Promise<UnlistenFn>;
}

function currentBridge(): DesktopBridge | undefined {
  if (typeof window === "undefined") return undefined;
  const bridge = (window as Window & { serpens?: DesktopBridge }).serpens;
  if (typeof bridge?.invoke === "function" && typeof bridge.listen === "function") return bridge;
  return undefined;
}

export function isSerpens(): boolean {
  return currentBridge() !== undefined;
}

export function requireBridge(): DesktopBridge {
  const bridge = currentBridge();
  if (!bridge) throw new Error("SERPENS_UNAVAILABLE");
  return bridge;
}
