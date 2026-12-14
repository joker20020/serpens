import {Window, getAllWindows, getCurrentWindow} from "./window.js";
import {clearProfile} from "./app.js";
import type {EventHandler, EventTarget, ScopedEvent} from "./event.js";
import type {PositionValue, SizeValue} from "./dpi.js";

/** Embedded WebViews have a dedicated native host and document identity. */
export class Webview {
  constructor(readonly window: Window) {}
  static getCurrent() { return getCurrentWebview(); }
  static getAll() { return getAllWebviews(); }
  static async getByLabel(label: string) {
    const window = await Window.getByLabel(label);
    return window ? new Webview(window) : null;
  }
  static async create(label: string) { return new Webview(await Window.create(label, "webview")); }
  position() { return this.window.outerPosition(); }
  size() { return this.window.innerSize(); }
  close() { return this.window.close(); }
  listen<T = unknown>(event: string, handler: EventHandler<ScopedEvent<T>>) { return this.window.listen(event, handler); }
  once<T = unknown>(event: string, handler: EventHandler<ScopedEvent<T>>) { return this.window.once(event, handler); }
  emit<T>(event: string, payload?: T) { return this.window.emit(event, payload); }
  emitTo<T>(target: EventTarget, event: string, payload?: T) { return this.window.emitTo(target, event, payload); }
  setAutoResize(enabled: boolean) { return this.window.setAutoResize(enabled); }
  setSize(value: SizeValue) { return this.window.setSize(value); }
  setPosition(value: PositionValue) { return this.window.setPosition(value); }
  setFocus() { return this.window.setFocus(); }
  hide() { return this.window.hide(); }
  show() { return this.window.show(); }
  setZoom(scale: number) { return this.window.setZoom(scale); }
  reparent() { return this.window.reparent(); }
  async clearAllBrowsingData() {
    if (this.window !== getCurrentWindow()) throw new Error("Only the current WebView can clear its profile");
    return clearProfile();
  }
  setBackgroundColor(color: string) { return this.window.setBackgroundColor(color); }
  onDragDropEvent(handler: Parameters<Window["onDragDropEvent"]>[0]) { return this.window.onDragDropEvent(handler); }
}
export const getCurrentWebview = () => new Webview(getCurrentWindow());
export async function getAllWebviews() {
  return (await getAllWindows()).map(window => new Webview(window));
}
