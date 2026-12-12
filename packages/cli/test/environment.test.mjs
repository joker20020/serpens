import assert from "node:assert/strict";
import { existsSync, mkdirSync, mkdtempSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import test from "node:test";
import { runDesktop } from "../src/commands.mjs";

test("requires a manually synchronized project without creating uv state", (t) => {
  const root = mkdtempSync(join(tmpdir(), "serpens-npm-"));
  t.after(() => rmSync(root, { recursive: true }));
  const desktop = join(root, "src-serpens");
  mkdirSync(desktop);
  writeFileSync(join(desktop, "serpens.toml"), "[app]\n");
  // Invalid intentionally: no command should be resolving project metadata yet.
  writeFileSync(join(desktop, "pyproject.toml"), "not valid TOML");

  assert.throws(() => runDesktop("doctor", [], root), /uv sync/);
  assert.equal(existsSync(join(desktop, ".venv")), false);
  assert.equal(existsSync(join(desktop, "uv.lock")), false);
});
