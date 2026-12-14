/// <reference lib="esnext.disposable" preserve="true" />
import { SERIALIZE_TO_IPC_FN } from "./dpi.js";
export { SERIALIZE_TO_IPC_FN };
import { requireBridge, type InvokeOptions } from "./bridge.js";

export { isSerpens, type InvokeOptions } from "./bridge.js";

/** Invoke an authorized Python command in the current window. */
export async function invoke<T = unknown>(
  command: string,
  args: object = {},
  options?: InvokeOptions,
): Promise<T> {
  return requireBridge().invoke<T>(command, args, options);
}

export type Scope = {allow: string[]; deny: string[]};

export function checkPermissions(permission: string) {
  return invoke<Scope>("serpens.permissions", {permission});
}

export function requestPermissions<T>(plugin: string, category: string) {
  if (!/^[a-z][a-z0-9_-]*$/.test(plugin)) throw new Error("INVALID_ARGUMENT");
  return invoke<T>(plugin + ".request", {category});
}

export class PluginListener {
  constructor(readonly unregister: () => Promise<void>) {}
  [Symbol.asyncDispose]() { return this.unregister(); }
}

export async function addPluginListener<T>(plugin: string, event: string, filter: Record<string,string>,
                                            handler: (value: T) => void | Promise<void>) {
  const unregister = await requireBridge().listen<T>(plugin + "." + event, filter, handler);
  return new PluginListener(unregister);
}

export function transformCallback<T>(callback: (message: T) => void | Promise<void>, once = false) {
  let active = true;
  return (message: T) => {
    if (!active) return;
    if (once) active = false;
    return callback(message);
  };
}

export class Channel<T = unknown> {
  readonly id = crypto.randomUUID();
  private tail = Promise.resolve();
  private readonly registered: Promise<() => Promise<void>>;
  private closed = false;
  onmessage: (payload: T) => void | Promise<void>;

  constructor(handler: (payload: T) => void | Promise<void> = () => {}) {
    this.onmessage = handler;
    this.registered = requireBridge().listen<{id: string; data: T}>("serpens.channel", {stream: "receive"}, msg => {
      if (msg.id !== this.id || this.closed) return;
      const delivery = this.tail.then(() => { if (!this.closed) return this.onmessage(msg.data); });
      this.tail = delivery.catch(() => {});
      return delivery;
    });
  }

  async ready() { await this.registered; return this.id; }
  async close() {
    if (this.closed) return;
    this.closed = true;
    await (await this.registered)();
  }
  [Symbol.asyncDispose]() { return this.close(); }
  [SERIALIZE_TO_IPC_FN]() { return this.id; }
  toJSON() { return this[SERIALIZE_TO_IPC_FN](); }
}

export class Resource {
  private closing?: Promise<void>;
  constructor(readonly rid: string) {}
  [Symbol.asyncDispose]() { return this.close(); }
  close(): Promise<void> {
    return this.closing ??= invoke("serpens.resource", {action: "close", options: {handle: this.rid}})
      .then(() => {}).catch(error => { this.closing = undefined; throw error; });
  }
}

export class Binary extends Resource {
  static async fromBytes(input: Uint8Array | ArrayBuffer | number[]) {
    const data = input instanceof Uint8Array ? input : new Uint8Array(input);
    if (data.length > 8 * 1024 * 1024) throw new Error("RESOURCE_TOO_LARGE");
    const handle = await invoke<string>("serpens.resource", {action: "create", options: {}});
    const result = new Binary(handle);
    try {
      for (let offset = 0; offset < data.length; offset += 16384) {
        const chunk = data.subarray(offset, offset + 16384);
        const value = btoa(String.fromCharCode(...chunk));
        await invoke("serpens.resource", {action: "write", options: {handle, offset, data: value}});
      }
      return result;
    } catch (error) {
      await result.close().catch(() => {});
      throw error;
    }
  }
  static async fromPath(name: string) {
    const {handle} = await invoke<{handle: string}>("serpens.asset", {operation: "open", name});
    return new Binary(handle);
  }
  async bytes(): Promise<Uint8Array<ArrayBuffer>> {
    const handle = this.rid;
    const {length} = await invoke<{length: number}>("serpens.resource", {action: "size", options: {handle}});
    const data = new Uint8Array(length);
    for (let offset = 0; offset < length; offset += 16384) {
      const encoded = await invoke<string>("serpens.resource", {action: "read", options: {handle, offset}});
      data.set(Uint8Array.from(atob(encoded), c => c.charCodeAt(0)), offset);
    }
    return data;
  }
}

/** Accepts a manifest resource name. Call URL.revokeObjectURL when finished. */
export async function convertFileSrc(name: string) {
  const bridge = requireBridge();
  if (bridge.convertFileSrc) return bridge.convertFileSrc(name);
  const file = await Binary.fromPath(name);
  try {
    return URL.createObjectURL(new Blob([await file.bytes()]));
  } finally {
    await file.close();
  }
}
