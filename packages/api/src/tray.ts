import { invoke } from "./core.js";

async function trayAction(action: "open" | "dismiss" | "exit"): Promise<void> {
  await invoke("serpens.tray.action", { action });
}

export const restoreMainWindow = () => trayAction("open");
export const dismissMenu = () => trayAction("dismiss");
export const exitApp = () => trayAction("exit");

import {desktop} from "./desktop.js";
import {listen, type EventHandler} from "./event.js";
import type {Menu} from "./menu.js";

export interface TrayOptions {
  id: string;
  menu?: Menu;
  tooltip?: string;
  title?: string;
  template?: boolean;
  tempDir?: string;
  nativeIcon?: string;
  visible?: boolean;
  icon?: string;
  left?: boolean;
  right?: boolean;
}
export interface TrayEvent {
  id: string;
  kind: "enter" | "leave" | "move" | "left" | "right" | "middle" | "double-click" | "keyboard";
  x: number;
  y: number;
}

export class TrayIcon {
  private static readonly owned = new Map<string, TrayIcon>();
  private detach?: () => void;
  private constructor(readonly id: string) {}
  private action<T>(action: string, patch: object = {}) {
    return desktop<T>("serpens.tray.control", {action, value: {...patch, id: this.id}});
  }
  static async new({id, menu, ...options}: TrayOptions) {
    const icon = new TrayIcon(id);
    await icon.action("create", {...options, items: menu?.toJSON() ?? []});
    TrayIcon.owned.set(id, icon);
    icon.observe(menu);
    return icon;
  }
  static async getById(id: string) {
    const icon = TrayIcon.owned.get(id) ?? new TrayIcon(id);
    if (!await icon.action("get")) return null;
    TrayIcon.owned.set(id, icon);
    return icon;
  }
  static async removeById(id: string) {
    const icon = TrayIcon.owned.get(id) ?? new TrayIcon(id);
    const removed = await icon.action<boolean>("remove");
    icon.detach?.();
    TrayIcon.owned.delete(id);
    return removed;
  }
  private observe(menu?: Menu) {
    this.detach?.();
    this.detach = menu?.watch(() => this.update({items: menu.toJSON()}));
  }
  private async update(patch: object) {
    if (TrayIcon.owned.get(this.id) !== this) throw new Error("STALE_TRAY");
    await this.action("update", patch);
  }
  async setMenu(menu?: Menu) {
    await this.update({items: menu?.toJSON() ?? []});
    this.observe(menu);
  }
  setIcon(icon: string | null) { return this.update({icon}); }
  setNativeIcon(nativeIcon: string | null) { return this.update({nativeIcon, icon: null}); }
  setTitle(title: string | null) { return this.update({title: title ?? ""}); }
  setTempDirPath(tempDir: string | null) { return this.update({tempDir}); }
  setIconTemplated(icon: string | null) { return this.update({icon, nativeIcon: null, template: true}); }
  setIconAsTemplate(template: boolean) { return this.update({template}); }
  setIconWithAsTemplate(icon: string | null, template: boolean) { return this.update({icon, template, nativeIcon: null}); }
  setTooltip(tooltip: string) { return this.update({tooltip}); }
  setVisible(visible: boolean) { return this.update({visible}); }
  setShowMenuOnLeftClick(left: boolean) { return this.update({left}); }
  setMenuOnLeftClick(left: boolean) { return this.setShowMenuOnLeftClick(left); }
  setShowMenuOnRightClick(right: boolean) { return this.update({right}); }
  async showMenu() {
    if (TrayIcon.owned.get(this.id) !== this) throw new Error("STALE_TRAY");
    return this.action<boolean>("popup");
  }
  onEvent(handler: EventHandler<TrayEvent>) {
    return listen<TrayEvent>("serpens.tray.event", {id: this.id}, event => {
      if (TrayIcon.owned.get(this.id) === this) return handler(event);
    });
  }
  async close() {
    if (TrayIcon.owned.get(this.id) === this) await TrayIcon.removeById(this.id);
  }
}
