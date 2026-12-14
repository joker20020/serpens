import { invoke, isSerpens, listen, path, type UnlistenFn } from "@serpens-app/api";
import { type InvokeOptions } from "@serpens-app/api/core";
import { once, type EventFilter } from "@serpens-app/api/event";
import { appDataDir } from "@serpens-app/api/path";

const options: InvokeOptions = { signal: new AbortController().signal, timeoutMs: 1000 };
const reply: Promise<{ message: string }> = invoke("app.ping", { scope: "desktop" }, options);
const filter: EventFilter = { collection: "personal" };
const cancel: Promise<UnlistenFn> = once<{ id: number }>("notes.changed", filter, event => {
  event.id.toFixed();
});
const unsubscribe: Promise<UnlistenFn> = listen<{ id: number }>("notes.changed", filter, event => {
  event.id.toFixed();
  // @ts-expect-error The event type has no message field.
  event.message;
});
const running: boolean = isSerpens();
const locations: Promise<string | null>[] = [appDataDir(), path.audioDir(), path.videoDir()];
// @ts-expect-error A missing directory is represented by null.
const required: Promise<string> = path.downloadDir();
// @ts-expect-error The IPC timeout is a duration in milliseconds.
invoke("app.ping", {}, { timeoutMs: "5s" });
