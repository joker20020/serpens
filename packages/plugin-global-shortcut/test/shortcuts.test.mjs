import assert from "node:assert/strict";
import test from "node:test";
import { register, unregister, unregisterAll, isRegistered } from "@serpens-app/plugin-global-shortcut";

function fixture(t) {
  const subscriptions = new Map();
  const active = new Set();
  globalThis.window = { serpens: {
    async listen(topic, filter, listener) {
      assert.equal(topic, "shortcuts.triggered");
      if (filter.action === "blocked") throw new Error("PERMISSION_DENIED");
      subscriptions.set(filter.action, listener);
      return () => subscriptions.delete(filter.action);
    },
    async invoke(name, {action, actions}) {
      if (name === "shortcuts.is_registered") return {registered: active.has(action)};
      if (name === "shortcuts.register") {
        if (actions.includes("conflict")) return {ok: false, code: "UNAVAILABLE"};
        for (const id of actions) {
          active.add(id);
          subscriptions.get(id)({action: id, id: 1, shortcut: "Ctrl+K", state: "Pressed"});
        }
      } else {
        assert.equal(name, "shortcuts.unregister");
        for (const id of actions) active.delete(id);
      }
      return {ok: true, code: ""};
    },
  }};
  t.after(async () => { await unregisterAll(); delete globalThis.window; });
  return subscriptions;
}

test("binds before the first event and releases owned subscriptions", async t => {
  const subscriptions = fixture(t);
  const seen = [];
  await register(["restore", "hide"], e => { seen.push(e.action); });
  assert.deepEqual(seen, ["restore", "hide"]);
  assert.equal(await isRegistered("restore"), true);
  await assert.rejects(register("restore", () => {}), /ALREADY_REGISTERED/);
  await unregister("restore");
  assert.equal(await isRegistered("restore"), false);
  assert.deepEqual([...subscriptions.keys()], ["hide"]);
  await unregisterAll();
  assert.equal(subscriptions.size, 0);
});

test("removes provisional listeners on partial denial and native conflict", async t => {
  const subscriptions = fixture(t);
  await register("first", () => {});
  await assert.rejects(register(["a","blocked"], () => {}), /PERMISSION_DENIED/);
  await assert.rejects(register(["a","conflict"], () => {}), /UNAVAILABLE/);
  assert.deepEqual([...subscriptions.keys()], ["first"]);
});

test("observes a lost native grant and can bind the action again", async t => {
  const listeners = fixture(t);
  await register("toggle", () => {});
  await window.serpens.invoke("shortcuts.unregister", {actions: ["toggle"]});
  assert.equal(await isRegistered("toggle"), false);
  assert.equal(listeners.size, 0);
  await register("toggle", () => {});
  assert.equal(await isRegistered("toggle"), true);
});

test("serializes concurrent registrations and prevents duplicate callbacks", async t => {
  fixture(t);
  const results = await Promise.allSettled([register("one", () => {}), register("one", () => {})]);
  assert.deepEqual(results.map(r => r.status), ["fulfilled", "rejected"]);
});
