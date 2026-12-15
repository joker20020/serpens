import test from "node:test"
import assert from "node:assert/strict"
import {cli, store, fs, http, updater} from "@serpens-app/plugin-desktop"

test("keeps scopes, cancellation and plugin-specific envelopes intact", async t => {
  const calls = []
  globalThis.window = {serpens: {
    async invoke(...args) {
      calls.push(args)
      if (args[0] === "fs.remove") return {ok:false,code:"INVALID_PATH"}
      return {ok:true,value:{}}
    },
    async listen(event, filter, callback) {
      calls.push([event,filter])
      await callback({requestId:"x",value:'["--view=notes"]'})
      return () => {}
    },
  }}
  t.after(() => { delete globalThis.window })
  await store.set("books","active",true)
  assert.deepEqual(calls[0].slice(0,2), ["store.set",{scope:"books",params:{key:"active",value:true}}])
  await assert.rejects(fs.remove("books","../escape"), /INVALID_PATH/)
  const signal = new AbortController().signal
  await http.get("example",{signal})
  assert.equal(calls[2][2].signal,signal)
  await cli.onArguments(event => assert.deepEqual(event.argv,["--view=notes"]))
  assert.deepEqual(calls[3],["cli.arguments",{route:"launch"}])
  await updater.install("stable","1.2.3")
  assert.deepEqual(calls[4][1],{channel:"stable",version:"1.2.3"})
  await updater.check("stable", {signal, timeoutMs:35000})
  assert.deepEqual(calls[5], ["updater.check", {channel:"stable"}, {signal, timeoutMs:35000}])
  await updater.onChange("stable", () => {})
  assert.deepEqual(calls[6], ["updater.changed", {channel:"stable"}])
})
