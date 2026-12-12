import assert from "node:assert/strict";
import { execFileSync } from "node:child_process";
import { mkdirSync, mkdtempSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import test from "node:test";
import { fileURLToPath } from "node:url";
import { pluginArguments } from "../src/commands.mjs";

test("advertises the npm plugin installer", () => {
  const bin = fileURLToPath(new URL("../bin/serpens.mjs", import.meta.url));
  const help = execFileSync(process.execPath, [bin, "--help"], { encoding: "utf8" });
  assert.match(help, /plugin add <name\|wheel>/);
});

test("forwards a local wheel relative to the npm caller before switching to the Python project", (t) => {
  const root = mkdtempSync(join(tmpdir(), "serpens-plugin-"));
  t.after(() => rmSync(root, { recursive: true }));
  const cwd = join(root, "frontend directory");
  const desktop = join(cwd, "src-serpens");
  mkdirSync(desktop, { recursive: true });
  const wheel = "plugin fixture.whl";
  writeFileSync(join(cwd, wheel), "");
  assert.deepEqual(pluginArguments(["add", wheel], { desktop, root, cwd }), ["add", join(cwd, wheel)]);
  assert.deepEqual(pluginArguments(["add", "serpens-notes"], { desktop, root, cwd }), ["add", "serpens-notes"]);
});
