import { invoke } from "@serpens-app/api/core";
import { listen, type UnlistenFn } from "@serpens-app/api/event";

export interface ShortcutEvent {
  action: string;
  shortcut: string;
  id: number;
  state: "Pressed" | "Released";
}

type Result = { ok: boolean; code: string };
type Actions = string | readonly string[];
const listeners = new Map<string, UnlistenFn>();
let pending = Promise.resolve();

function serialize(operation: () => Promise<void>): Promise<void> {
  const task = pending.then(operation);
  pending = task.catch(() => {});
  return task;
}

function ids(actions: Actions): string[] {
  const names = typeof actions === "string" ? [actions] : [...actions];
  if (!names.length || new Set(names).size !== names.length ||
      names.some(name => typeof name !== "string" || !name)) throw new Error("INVALID_ARGUMENT");
  return names;
}

async function change(command: string, actions: string[]): Promise<void> {
  const result = await invoke<Result>(command, {actions});
  if (!result.ok) throw new Error(result.code);
}

/** Register actions defined in serpens.toml. Each requires both register and listen grants. */
export function register(actions: Actions, handler: (event: ShortcutEvent) => void | Promise<void>): Promise<void> {
  const input = typeof actions === "string" ? actions : [...actions];
  return serialize(async () => {
    const names = ids(input);
    if (typeof handler !== "function") throw new Error("INVALID_ARGUMENT");
    if (names.some(name => listeners.has(name))) throw new Error("ALREADY_REGISTERED");
    const added = new Map<string, UnlistenFn>();
    try {
      for (const action of names) {
        const stop = await listen<ShortcutEvent>("shortcuts.triggered", {action}, handler);
        added.set(action, stop);
      }
      await change("shortcuts.register", names);
      for (const [name, stop] of added) listeners.set(name, stop);
    } catch (error) {
      await Promise.allSettled([...added.values()].map(stop => stop()));
      throw error;
    }
  });
}

export async function isRegistered(action: string): Promise<boolean> {
  let registered = false;
  await serialize(async () => {
    registered = (await invoke<{registered: boolean}>("shortcuts.is_registered", {action})).registered;
    // A compositor can revoke a portal grant independently of this document.
    if (!registered) {
      const stop = listeners.get(action);
      listeners.delete(action);
      await stop?.();
    }
  });
  return registered;
}

async function release(names: string[]): Promise<void> {
  await change("shortcuts.unregister", names);
  const stops = names.map(name => listeners.get(name));
  for (const name of names) listeners.delete(name);
  await Promise.all(stops.map(stop => stop?.()));
}

export function unregister(actions: Actions): Promise<void> {
  const input = typeof actions === "string" ? actions : [...actions];
  return serialize(() => release(ids(input)));
}

/** Only unregister actions bound through this module in this document. */
export function unregisterAll(): Promise<void> {
  return serialize(async () => {
    if (listeners.size) await release([...listeners.keys()]);
  });
}
