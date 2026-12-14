import type { EventHandler, InvokeOptions } from "./bridge.js";

type Handler = (command: string, args: object, options?: InvokeOptions) => unknown;
type Entry = {label: string; topic: string; filter: Record<string,string>; handler: EventHandler<any>};
const listeners = new Set<Entry>();
let label = "main";
let labels = ["main"];
let responder: Handler | undefined;
let installed = false;
let original: PropertyDescriptor | undefined;
let createdWindow = false;
const urls = new Set<string>();

function install() {
  if (installed) return;
  if (typeof window === "undefined") {
    Object.defineProperty(globalThis, "window", {configurable: true, value: {}});
    createdWindow = true;
  }
  original = Object.getOwnPropertyDescriptor(window, "serpens");
  if (original && !original.configurable) throw new Error("NATIVE_BRIDGE_ACTIVE");
  Object.defineProperty(window, "serpens", {configurable: true, value: {
    async invoke(command: string, args: Record<string,any>, options?: InvokeOptions) {
      if (!installed) throw new Error("SERPENS_UNAVAILABLE");
      if (options?.signal?.aborted) throw new Error("CANCELLED");
      if (command === "serpens.window.control" && args.action === "label") return label;
      if (command === "serpens.event.emit") {
        const [event, target] = args.route.split("@");
        const payload = {event, target, source: label, payload: args.body.payload ?? null};
        const matches = [...listeners].filter(item => item.topic === "serpens.event" &&
          item.filter.event === event && (target === "*" || target === item.label));
        for (const entry of matches) await entry.handler(structuredClone(payload));
        return matches.length;
      }
      if (command === "serpens.asset" && args.operation === "open" && mockUrl) return {handle: args.name};
      if (!responder) throw new Error("UNMOCKED_COMMAND");
      return responder(command, args, options);
    },
    async listen(topic: string, filter: Record<string,string>, handler: EventHandler<any>) {
      const entry = {label, topic, filter, handler};
      listeners.add(entry);
      return async () => { listeners.delete(entry); };
    },
    convertFileSrc(name: string) {
      if (!mockUrl) throw new Error("UNMOCKED_COMMAND");
      const url = URL.createObjectURL(new Blob([name]));
      urls.add(url);
      return url;
    },
  }});
  installed = true;
}

let mockUrl = false;
export function mockIPC(handler: Handler) {
  install();
  responder = handler;
}
export function mockWindows(current: string, ...others: string[]) {
  install();
  labels = [current, ...others];
  label = current;
  return {labels: [...labels], select(name: string) {
    if (!labels.includes(name)) throw new Error("UNKNOWN_WINDOW");
    label = name;
  }};
}
export function mockConvertFileSrc() {
  install();
  mockUrl = true;
}
export function clearMocks() {
  if (!installed) return;
  listeners.clear();
  responder = undefined;
  labels = [label = "main"];
  mockUrl = false;
  for (const url of urls) URL.revokeObjectURL(url);
  urls.clear();
  if (original) Object.defineProperty(window, "serpens", original);
  else Reflect.deleteProperty(window, "serpens");
  if (createdWindow) Reflect.deleteProperty(globalThis, "window");
  createdWindow = installed = false;
}
