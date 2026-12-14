import {getCurrentWindow} from "./window.js";
import {exit} from "./app.js";
import {desktop} from "./desktop.js";
import {listen, type EventHandler} from "./event.js";
import type {PositionValue} from "./dpi.js";

export interface MenuEntry {
  id: string;
  text?: string;
  enabled?: boolean;
  accelerator?: string;
  checked?: boolean;
  separator?: boolean;
  icon?: string;
  nativeIcon?: string;
  items?: MenuEntry[];
}
export interface Selection {id: string; checked: boolean | null}
type Refresh = () => Promise<void>;

export class MenuItem {
  readonly id: string;
  protected readonly updates = new Set<Refresh>();
  protected constructor(protected data: MenuEntry) { this.id = data.id; }
  static async new(options: MenuEntry) { return new MenuItem({...options}); }
  text() { return this.data.text ?? ""; }
  isEnabled() { return this.data.enabled !== false; }
  setEnabled(enabled: boolean) { return this.update({enabled}); }
  setText(text: string) { return this.update({text}); }
  setAccelerator(accelerator: string | undefined) { return this.update({accelerator}); }
  protected async refresh() { await Promise.all([...this.updates].map(fn => fn())); }
  protected async update(patch: Partial<MenuEntry>) {
    const previous = this.data;
    this.data = {...this.data, ...patch};
    try { await this.refresh(); }
    catch (error) {
      this.data = previous;
      await this.refresh().catch(() => {});
      throw error;
    }
  }
  watch(update: Refresh) {
    this.updates.add(update);
    return () => this.updates.delete(update);
  }
  onSelected(handler: EventHandler<Selection>) {
    return listen<Selection>("serpens.menu.selected", {id: this.id}, event => {
      if (event.checked !== null) this.data.checked = event.checked;
      return handler(event);
    });
  }
  toJSON(): MenuEntry { return {...this.data}; }
}

export class CheckMenuItem extends MenuItem {
  static override async new(options: MenuEntry) { return new CheckMenuItem({checked: false, ...options}); }
  isChecked() { return Boolean(this.data.checked); }
  setChecked(checked: boolean) { return this.update({checked}); }
}

export class IconMenuItem extends MenuItem {
  static override async new(options: MenuEntry) { return new IconMenuItem({...options}); }
  setIcon(icon?: string) { return this.update({icon, nativeIcon: undefined}); }
  setNativeIcon(nativeIcon?: string) { return this.update({nativeIcon, icon: undefined}); }
}

const roles = {
  Minimize: () => getCurrentWindow().minimize(),
  Maximize: () => getCurrentWindow().toggleMaximize(),
  Hide: () => getCurrentWindow().hide(),
  CloseWindow: () => getCurrentWindow().close(),
  Quit: () => exit().then(() => {}),
};
export type MenuRole = keyof typeof roles | "Separator";

export class PredefinedMenuItem extends MenuItem {
  private unsubscribe?: () => Promise<void>;
  static override async new(options: MenuEntry & {item?: MenuRole}) {
    const {item, ...entry} = options;
    if (item === "Separator" || entry.separator) return this.separator(entry.id);
    if (!item || !Object.hasOwn(roles, item)) throw new Error("INVALID_ARGUMENT");
    const result = new PredefinedMenuItem({text: item, ...entry});
    result.unsubscribe = await result.onSelected(roles[item]);
    return result;
  }
  async close() {
    await this.unsubscribe?.();
    this.unsubscribe = undefined;
  }
  static async separator(id = crypto.randomUUID() as string) { return new PredefinedMenuItem({id, separator: true}); }
}

export class Menu {
  private children: MenuItem[] = [];
  private detach: (() => void)[] = [];
  private readonly updates = new Set<Refresh>();
  private static installed?: Menu;
  private static application?: Menu;
  constructor(items: readonly MenuItem[] = []) { this.replace([...items]); }
  static async new(items: readonly MenuItem[] = []) { return new Menu(items); }
  private owned: PredefinedMenuItem[] = [];
  static async default() {
    const menu = new Menu();
    try {
      for (const item of ["Minimize", "Maximize", "CloseWindow", "Separator", "Quit"] as const) {
        menu.owned.push(await PredefinedMenuItem.new({id: "default-" + item, item,
          text: item === "CloseWindow" ? "Close" : item}));
      }
      menu.replace([await Submenu.new({id: "default-window", text: "Window"}, menu.owned)]);
      return menu;
    } catch (error) {
      await menu.close();
      throw error;
    }
  }
  private replace(items: MenuItem[]) {
    if (new Set(items.map(item => item.id)).size !== items.length) throw new Error("Duplicate item");
    for (const child of items) {
      if (child instanceof Submenu && child.menu.includes(this)) throw new Error("Menu cycle");
    }
    this.detach.forEach(stop => stop());
    this.children = items;
    this.detach = items.map(item => item.watch(() => this.refresh()));
  }
  private includes(menu: Menu): boolean {
    return this === menu || this.children.some(item => item instanceof Submenu && item.menu.includes(menu));
  }
  private async refresh() {
    if (Menu.application === this) await this.setAsAppMenu();
    else if (Menu.installed === this) await this.setAsWindowMenu();
    await Promise.all([...this.updates].map(fn => fn()));
  }
  watch(update: Refresh) {
    this.updates.add(update);
    return () => this.updates.delete(update);
  }
  private async commit(items: MenuItem[]) {
    const before = this.children;
    this.replace(items);
    try { await this.refresh(); }
    catch (error) { this.replace(before); await this.refresh().catch(() => {}); throw error; }
  }
  items() { return [...this.children]; }
  get(id: string) { return this.children.find(child => child.id === id) ?? null; }
  append(...items: MenuItem[]) { return this.insert(this.children.length, ...items); }
  prepend(...items: MenuItem[]) { return this.insert(0, ...items); }
  insert(index: number, ...items: MenuItem[]) {
    if (!Number.isInteger(index) || index < 0 || index > this.children.length) throw new RangeError("Invalid index");
    const next = this.items();
    next.splice(index, 0, ...items);
    return this.commit(next);
  }
  async removeAt(index: number) {
    if (!Number.isInteger(index) || index < 0 || index >= this.children.length) return null;
    const next = this.items();
    const [item] = next.splice(index, 1);
    await this.commit(next);
    return item;
  }
  remove(item: MenuItem) { return this.removeAt(this.children.indexOf(item)); }
  toJSON() { return this.children.map(item => item.toJSON()); }
  popup(position?: PositionValue) {
    return desktop<boolean>("serpens.menu.control", {action: "popup", value: {items: this.toJSON(), position}});
  }
  async setAsAppMenu() {
    await desktop("serpens.menu.control", {action: "install-app", value: {items: this.toJSON()}});
    Menu.application = this;
    Menu.installed = undefined;
  }
  async setAsWindowMenu() {
    await desktop("serpens.menu.control", {action: "install", value: {items: this.toJSON()}});
    Menu.installed = this;
  }
  async close() {
    if (Menu.application === this) {
      await desktop("serpens.menu.control", {action: "remove-app", value: {}});
      Menu.application = undefined;
    }
    if (Menu.installed === this) {
      await desktop("serpens.menu.control", {action: "remove", value: {}});
      Menu.installed = undefined;
    }
    this.replace([]);
    this.updates.clear();
    await Promise.all(this.owned.splice(0).map(item => item.close()));
  }
}

export class Submenu extends IconMenuItem {
  readonly menu: Menu;
  private constructor(options: MenuEntry, items: readonly MenuItem[]) {
    super({...options});
    this.menu = new Menu(items);
    this.menu.watch(() => this.refresh());
  }
  static override async new(options: MenuEntry, items: readonly MenuItem[] = []) { return new Submenu(options, items); }
  async setAsWindowsMenuForNSApp() {
    await desktop("serpens.menu.control", {action: "windows-menu", value: {id: this.id}});
  }
  async setAsHelpMenuForNSApp() {
    await desktop("serpens.menu.control", {action: "help-menu", value: {id: this.id}});
  }
  items() { return this.menu.items(); }
  get(id: string) { return this.menu.get(id); }
  append(...items: MenuItem[]) { return this.menu.append(...items); }
  prepend(...items: MenuItem[]) { return this.menu.prepend(...items); }
  insert(index: number, ...items: MenuItem[]) { return this.menu.insert(index, ...items); }
  remove(item: MenuItem) { return this.menu.remove(item); }
  removeAt(index: number) { return this.menu.removeAt(index); }
  popup(position?: PositionValue) { return this.menu.popup(position); }
  override toJSON() { return {...this.data, items: this.menu.toJSON()}; }
}
