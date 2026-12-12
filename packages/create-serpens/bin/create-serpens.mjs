#!/usr/bin/env node
import { spawnSync } from "node:child_process";
import { generatorArguments } from "../src/arguments.mjs";

const input = process.argv.slice(2);
if (!input.length || input.includes("--help") || input.includes("-h")) {
  console.log("Usage: npm create serpens@latest my-app [-- --template vue|react|vanilla]");
  console.log("Install uv before creating the project. Vue is the default template.");
} else {
  try {
    const result = spawnSync("uv", generatorArguments(input), { stdio: "inherit" });
    if (result.error?.code === "ENOENT") {
      throw new Error("uv is required. Install it from https://docs.astral.sh/uv/getting-started/installation/.");
    }
    if (result.error) throw result.error;
    process.exitCode = result.status ?? 1;
  } catch (error) {
    console.error(`create-serpens: ${error.message}`);
    process.exitCode = 1;
  }
}
