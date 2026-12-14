import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import test from "node:test";
import { generatorArguments } from "../src/arguments.mjs";

const { version } = JSON.parse(readFileSync(new URL("../package.json", import.meta.url), "utf8"));

test("delegates template creation to the pinned Python distribution", () => {
  assert.deepEqual(generatorArguments(["my-app", "--template", "react"], {}), [
    "tool", "run", "--from", `serpens-desktop==${version}`, "serpens", "init", "my-app", "--template", "react",
  ]);
});

test("uses the same local wheel for bootstrap and the new uv project", () => {
  const wheel = resolve("directory with spaces", "serpens_desktop-0.1.0-py3-none-any.whl");
  assert.deepEqual(generatorArguments(["my-app", "--template=vue"], {
    SERPENS_FRAMEWORK_WHEEL: wheel,
    SERPENS_NPM_CLI: "file:/tmp/serpens-cli.tgz",
    SERPENS_NPM_API: "file:/tmp/serpens-api.tgz",
  }), [
    "tool", "run", "--from", wheel, "serpens", "init", "my-app", "--template=vue",
    "--framework-wheel", wheel, "--npm-cli", "file:/tmp/serpens-cli.tgz",
    "--npm-api", "file:/tmp/serpens-api.tgz",
  ]);
});
