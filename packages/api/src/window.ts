import { invoke } from "./core.js";

function query<T>(action: string) {
  return invoke<T>("serpens.window.control", { action, value: "" });
}

async function change(action: string, value = ""): Promise<void> {
  await invoke("serpens.window.control", { action, value });
}

const current = Object.freeze({
  label: () => query<string>("label"),
  title: () => query<string>("title"),
  setTitle: (title: string) => change("set-title", title),
  isDecorated: () => query<boolean>("is-decorated"),
  setDecorations: (enabled: boolean) => change("set-decorations", String(enabled)),
  isMaximized: () => query<boolean>("is-maximized"),
  maximize: () => change("maximize"),
  unmaximize: () => change("unmaximize"),
  toggleMaximize: () => change("toggle-maximize"),
  minimize: () => change("minimize"),
  unminimize: () => change("unminimize"),
  isVisible: () => query<boolean>("is-visible"),
  show: () => change("show"),
  hide: () => change("hide"),
  setFocus: () => change("set-focus"),
  startDragging: () => change("start-dragging"),
  close: () => change("close"),
});

export type DesktopWindow = typeof current;

/** The host identifies the caller. Requests cannot address a different window. */
export function getCurrentWindow(): DesktopWindow {
  return current;
}
