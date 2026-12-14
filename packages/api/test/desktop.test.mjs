import test from "node:test";
import assert from "node:assert/strict";
import { LogicalPosition, PhysicalSize, Position, Size } from "@serpens-app/api/dpi";
import { getCurrentWindow, Window } from "@serpens-app/api/window";
import { Menu, CheckMenuItem, Submenu } from "@serpens-app/api/menu";
import { TrayIcon } from "@serpens-app/api/tray";
import { Webview } from "@serpens-app/api/webview";

test("logical conversion preserves negative positions and serializes physical units", () => {
  const point = new Position(new LogicalPosition(-160, 120));
  assert.deepEqual(point.toPhysical(1.25).toJSON(), {x: -200, y: 150});
  const size = new Size(new PhysicalSize(300, 150));
  assert.deepEqual(size.toLogical(1.5).toJSON(), {width: 200, height: 100});
  assert.throws(() => size.toLogical(0), RangeError);
  assert.throws(() => new PhysicalSize(-1, 2), RangeError);
});

test("target window identity is never silently refreshed", async t => {
  const calls = [];
  globalThis.window = {serpens: {listen() {}, async invoke(command, args) {
    calls.push([command, args]);
    if (args.operation === "create:panel" || args.operation === "webview:nested")
      return {label: args.operation.split(":")[1], instance: "old"};
    if (args.instance === "old") return {error: "STALE_WINDOW"};
    return true;
  }}};
  t.after(() => { delete globalThis.window; });
  await getCurrentWindow().setSize(new PhysicalSize(300, 150));
  assert.equal(calls[0][1].operation, "set-size");
  const panel = await Window.create("panel");
  await assert.rejects(panel.show(), /STALE_WINDOW/);
  assert.equal(calls.at(-1)[1].operation, "show:panel");
  const nested = await Webview.create("nested");
  await assert.rejects(nested.setZoom(1.25), /STALE_WINDOW/);
  assert.equal(calls.at(-1)[1].operation, "set-zoom:nested");
  await assert.rejects(nested.clearAllBrowsingData(), /current WebView/);
  assert.equal(calls.at(-1)[1].operation, "set-zoom:nested");
});

test("nested menu updates installed bar and tray, then detaches both", async t => {
  const calls = [];
  globalThis.window = {serpens: {listen() {}, async invoke(command, args) {
    calls.push([command, args]);
    return true;
  }}};
  t.after(() => { delete globalThis.window; });
  const check = await CheckMenuItem.new({id: "toggle", text: "Preview", checked: false});
  const group = await Submenu.new({id: "file", text: "File"}, [check]);
  const menu = await Menu.new([group]);
  await assert.rejects(group.append(group), /cycle/);
  await assert.rejects(menu.append(group), /Duplicate/);
  await menu.setAsWindowMenu();
  const icon = await TrayIcon.new({id: "demo", menu});
  await check.setChecked(true);
  assert.deepEqual(calls.slice(-2).map(([, args]) => args.value.items[0].items[0].checked), [true, true]);
  await icon.close();
  await assert.rejects(icon.setVisible(false), /STALE_TRAY/);
  await assert.rejects(icon.showMenu(), /STALE_TRAY/);
  await menu.close();
  const count = calls.length;
  await check.setText("Test");
  assert.equal(calls.length, count);
});

test("default menu dispatches a scoped action and releases its listeners", async t => {
  const actions = [], handlers = new Map();
  globalThis.window = {serpens: {
    async listen(topic, {id}, handler) {
      assert.equal(topic, "serpens.menu.selected");
      handlers.set(id, handler);
      return async () => handlers.delete(id);
    },
    async invoke(name, args) { actions.push([name, args.action]); return true; },
  }};
  t.after(() => { delete globalThis.window; });
  const menu = await Menu.default();
  assert.equal(handlers.size, 4);
  await handlers.get("default-Minimize")({checked: null});
  assert.deepEqual(actions, [["serpens.window.control", "minimize"]]);
  await menu.close();
  assert.equal(handlers.size, 0);
});
