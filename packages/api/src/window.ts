import { invoke } from "./core.js";
import { desktop } from "./desktop.js";
import { emit, emitTo, listenEvent, listenSystem, once, type EventHandler, type EventTarget, type ScopedEvent, type UnlistenFn } from "./event.js";
import { PhysicalPosition, PhysicalSize, type PositionValue, type SizeValue } from "./dpi.js";

export interface Monitor {
  name: string;
  primary: boolean | null;
  scaleFactor: number;
  size: SizeValue;
  position: PositionValue;
  workArea: {size: SizeValue; position: PositionValue} | null;
}
export interface WindowInfo {
  label: string;
  instance: string;
  ready: boolean;
  parent: string | null;
  embedded: boolean;
}
export type Theme = "dark" | "light";
export type ResizeDirection = "West" | "East" | "North" | "South" | "NorthWest" | "NorthEast" | "SouthWest" | "SouthEast";
export type DragEvent = {type: "enter" | "over" | "leave" | "drop"; paths?: string[]; position?: PositionValue};

function manage<T>(operation: string, data?: unknown, instance = "") {
  return desktop<T>("serpens.window.manage", {operation, instance, value: data === undefined ? {} : {data}});
}

export class CloseRequestedEvent {
  private cancelled = false;
  constructor(private readonly id: string) {}
  async preventDefault() {
    if (!this.cancelled) {
      await manage("prevent-close", this.id);
      this.cancelled = true;
    }
  }
  isPreventDefault() { return this.cancelled; }
}

async function subscriptions(starts: (() => Promise<UnlistenFn>)[]): Promise<UnlistenFn> {
  const unlisten: UnlistenFn[] = [];
  const stop = async () => { await Promise.allSettled(unlisten.splice(0).map(fn => fn())); };
  try {
    for (const start of starts) unlisten.push(await start());
  } catch (error) {
    await stop();
    throw error;
  }
  return stop;
}

/** A snapshot of a specific native window. Calls on the current document need no lookup. */
export class Window {
  constructor(private readonly descriptor?: WindowInfo) {}
  static getCurrent() { return getCurrentWindow(); }
  static getAll() { return getAllWindows(); }
  static async getFocusedWindow() {
    const info = await manage<WindowInfo | null>("focused");
    return info ? new Window(info) : null;
  }
  static async getByLabel(label: string) {
    const info = await manage<WindowInfo | null>("get:" + label);
    return info ? new Window(info) : null;
  }
  static async create(label: string, kind: "create" | "child" | "webview" = "create") {
    return new Window(await manage<WindowInfo>(kind + ":" + label));
  }
  private request<T>(action: string, data?: unknown, legacy = false) {
    if (this.descriptor) return manage<T>(action + ":" + this.descriptor.label, data, this.descriptor.instance);
    if (legacy) return invoke<T>("serpens.window.control", {action, value: data === undefined ? "" : String(data)});
    return manage<T>(action, data);
  }
  private async change(action: string, data?: unknown, legacy = false): Promise<void> {
    await this.request(action, data, legacy);
  }
  async info() {
    if (!this.descriptor) return manage<WindowInfo>("current");
    const info = await manage<WindowInfo | null>("get:" + this.descriptor.label);
    if (!info || info.instance !== this.descriptor.instance) throw new Error("STALE_WINDOW");
    return info;
  }
  async reparent() {
    if (!this.descriptor) throw new Error("Expected a remote window handle");
    await this.change("reparent");
  }
  label() { return this.descriptor ? Promise.resolve(this.descriptor.label) : this.request<string>("label", undefined, true); }
  title() { return this.request<string>("title", undefined, true); }
  isDecorated() { return this.request<boolean>("is-decorated", undefined, true); }
  isMaximized() { return this.request<boolean>("is-maximized", undefined, true); }
  isVisible() { return this.request<boolean>("is-visible", undefined, true); }
  maximize() { return this.change("maximize", undefined, true); }
  unmaximize() { return this.change("unmaximize", undefined, true); }
  toggleMaximize() { return this.change("toggle-maximize", undefined, true); }
  minimize() { return this.change("minimize", undefined, true); }
  unminimize() { return this.change("unminimize", undefined, true); }
  show() { return this.change("show", undefined, true); }
  hide() { return this.change("hide", undefined, true); }
  setFocus() { return this.change("set-focus", undefined, true); }
  startDragging() { return this.change("start-dragging", undefined, true); }
  close() { return this.change("close", undefined, true); }
  setTitle(title: string) { return this.change("set-title", title, true); }
  setDecorations(enabled: boolean) { return this.change("set-decorations", enabled, true); }
  isFocused() { return this.request<boolean>("is-focused"); }
  isEnabled() { return this.request<boolean>("is-enabled"); }
  isMinimized() { return this.request<boolean>("is-minimized"); }
  isFullscreen() { return this.request<boolean>("is-fullscreen"); }
  isResizable() { return this.request<boolean>("is-resizable"); }
  isMaximizable() { return this.request<boolean>("is-maximizable"); }
  isMinimizable() { return this.request<boolean>("is-minimizable"); }
  isClosable() { return this.request<boolean>("is-closable"); }
  isAlwaysOnTop() { return this.request<boolean>("is-always-on-top"); }
  setAutoResize(enabled: boolean) { return this.change("set-auto-resize", enabled); }
  setEnabled(enabled: boolean) { return this.change("set-enabled", enabled); }
  setSimpleFullscreen(enabled: boolean) { return this.change("set-simple-fullscreen", enabled); }
  setFullscreen(enabled: boolean) { return this.change("set-fullscreen", enabled); }
  setResizable(enabled: boolean) { return this.change("set-resizable", enabled); }
  setMaximizable(enabled: boolean) { return this.change("set-maximizable", enabled); }
  setMinimizable(enabled: boolean) { return this.change("set-minimizable", enabled); }
  setClosable(enabled: boolean) { return this.change("set-closable", enabled); }
  setAlwaysOnTop(enabled: boolean) { return this.change("set-always-on-top", enabled); }
  setAlwaysOnBottom(enabled: boolean) { return this.change("set-always-on-bottom", enabled); }
  setSkipTaskbar(enabled: boolean) { return this.change("set-skip-taskbar", enabled); }
  setFocusable(enabled: boolean) { return this.change("set-focusable", enabled); }
  setContentProtected(enabled: boolean) { return this.change("set-content-protected", enabled); }
  setIgnoreCursorEvents(enabled: boolean) { return this.change("set-ignore-cursor-events", enabled); }
  setCursorGrab(enabled: boolean) { return this.change("set-cursor-grab", enabled); }
  setCursorVisible(enabled: boolean) { return this.change("set-cursor-visible", enabled); }
  setVisibleOnAllWorkspaces(enabled: boolean) { return this.change("set-visible-on-all-workspaces", enabled); }
  setTitleBarStyle(style: "transparent" | "overlay" | "visible") { return this.change("set-title-bar-style", style); }
  setBadgeCount(count: number | null) { return this.change("set-badge-count", count); }
  setBadgeLabel(label: string | null) { return this.change("set-badge-label", label); }
  setShadow(enabled: boolean) { return this.change("set-shadow", enabled); }
  async innerPosition() {
    const data = await this.request<PositionValue>("inner-position");
    return new PhysicalPosition(data.x, data.y);
  }
  async outerPosition() {
    const data = await this.request<PositionValue>("outer-position");
    return new PhysicalPosition(data.x, data.y);
  }
  async innerSize() {
    const data = await this.request<SizeValue>("inner-size");
    return new PhysicalSize(data.width, data.height);
  }
  async outerSize() {
    const data = await this.request<SizeValue>("outer-size");
    return new PhysicalSize(data.width, data.height);
  }
  scaleFactor() { return this.request<number>("scale-factor"); }
  theme() { return this.request<Theme>("theme"); }
  zoom() { return this.request<number>("zoom"); }
  setZoom(scale: number) { return this.change("set-zoom", scale); }
  center() { return this.change("center"); }
  destroy() { return this.change("destroy"); }
  requestUserAttention() { return this.change("request-attention"); }
  setTheme(theme: Theme | "system") { return this.change("set-theme", theme); }
  setEffects(effect: "mica" | "acrylic" | "tabbed") { return this.change("set-effects", effect); }
  clearEffects() { return this.change("clear-effects"); }
  setSize(size: SizeValue) { return this.change("set-size", size); }
  setOuterSize(size: SizeValue) { return this.change("set-outer-size", size); }
  setMinSize(size: SizeValue | null) { return this.change("set-min-size", size); }
  setMaxSize(size: SizeValue | null) { return this.change("set-max-size", size); }
  setSizeConstraints(min: SizeValue | null, max: SizeValue | null) {
    return this.change("set-size-constraints", {min, max});
  }
  setPosition(position: PositionValue) { return this.change("set-position", position); }
  setFullscreenOnMonitor(name: string) { return this.change("set-fullscreen-on-monitor", name); }
  setCursorIcon(icon: string) { return this.change("set-cursor-icon", icon); }
  setCursorPosition(position: PositionValue) { return this.change("set-cursor-position", position); }
  setBackgroundColor(rgb: string) { return this.change("set-background-color", rgb); }
  startResizeDragging(direction: ResizeDirection) { return this.change("start-resize-dragging", direction); }
  setIcon(file: string) { return this.change("set-icon", file); }
  setOverlayIcon(file: string | null) { return this.change("set-overlay-icon", file ?? ""); }
  setProgressBar(state: "none" | "indeterminate" | "normal" | "paused" | "error", progress = 0) {
    return this.change("set-progress-bar", {state, progress});
  }
  listen<T = unknown>(event: string, handler: EventHandler<ScopedEvent<T>>) {
    if (this.descriptor) throw new Error("Subscribe from the target document");
    return listenEvent(event, handler);
  }
  once<T = unknown>(event: string, handler: EventHandler<ScopedEvent<T>>) {
    if (this.descriptor) throw new Error("Subscribe from the target document");
    return once("serpens.event", {event}, handler);
  }
  emit<T>(event: string, payload?: T) { return emit(event, payload); }
  emitTo<T>(target: EventTarget, event: string, payload?: T) { return emitTo(target, event, payload); }
  private subscribe<T>(event: string, handler: EventHandler<T>) {
    if (this.descriptor) throw new Error("Subscribe from the target document");
    return listenSystem<T>(event, event => handler(event.payload));
  }
  onResized(handler: EventHandler<SizeValue>) { return this.subscribe("resize", handler); }
  onMoved(handler: EventHandler<PositionValue>) { return this.subscribe("move", handler); }
  onScaleChanged(handler: EventHandler<{scaleFactor: number}>) { return this.subscribe("scale-change", handler); }
  onThemeChanged(handler: EventHandler<Theme>) {
    return this.subscribe<{theme: Theme}>("theme-changed", e => handler(e.theme));
  }
  onFocusChanged(handler: EventHandler<boolean>) {
    return subscriptions(["focus", "blur"].map(event => () => this.subscribe(event, () => handler(event === "focus"))));
  }
  onCloseRequested(handler: EventHandler<CloseRequestedEvent>) {
    return this.subscribe<{id: string}>("close-requested", e => handler(new CloseRequestedEvent(e.id)));
  }
  onDragDropEvent(handler: EventHandler<DragEvent>) {
    return subscriptions((["enter","over","drop","leave"] as const).map(type =>
      () => this.subscribe<DragEvent>("drag-" + type, data => handler({...data, type}))));
  }
}

export type DesktopWindow = Window;
const current = new Window();
export function getCurrentWindow(): DesktopWindow { return current; }
export async function getAllWindows() {
  return (await manage<WindowInfo[]>("list")).map(info => new Window(info));
}
export const currentMonitor = () => manage<Monitor | null>("current-monitor");
export const primaryMonitor = () => manage<Monitor | null>("primary-monitor");
export const monitorFromPoint = (x: number, y: number) => manage<Monitor | null>("monitor-from-point", {x, y});
export const availableMonitors = () => manage<Monitor[]>("available-monitors");
export const cursorPosition = () => manage<PositionValue>("cursor-position");
