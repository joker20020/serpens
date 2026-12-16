#!/usr/bin/env node
import { createRequire } from "node:module";
import { runDesktop } from "../src/commands.mjs";
import { initDesktop } from "../src/init.mjs";

const { version } = createRequire(import.meta.url)("../package.json");
const [action, ...args] = process.argv.slice(2);
if (action === "--version" || action === "-V") {
  console.log(version);
} else if (!action || action === "--help" || action === "-h" || args.includes("--help") || args.includes("-h")) {
  console.log("Usage: serpens <init|dev|doctor|build|plugin|icon> [options]");
  console.log("  init [dir]   Add src-serpens to an existing frontend.");
  console.log("  dev          Build the frontend and open the desktop window from the uv environment.");
  console.log("  doctor       Inspect platform, environment and IPC configuration.");
  console.log("  build        Build the frontend and package the desktop application.");
  console.log("  build/doctor --compiler <path>  Select Visual Studio, x64 cl.exe or a Unix C compiler (SERPENS_CC).");
  console.log("  plugin add <name|wheel>   Install and enable a Serpens plugin with uv.");
  console.log("  icon <file>  Generate PNG, ICO and ICNS icons. Use --output for the target directory.");
  console.log("  dev --hmr    Start the local Vite server. Enable the Windows inspector with --devtools.");
  console.log("Options: --project <path>, --mode brownfield|isolation, --python-mode cython|source, --format bundle|installer|msi|msix|deb|appimage|rpm|flatpak|snap|aur|app|dmg|pkg|mas, --output <path>");
} else {
  try {
    if (action === "init") {
      initDesktop(args, version);
    } else if (["dev", "doctor", "build", "plugin", "icon"].includes(action)) {
      await runDesktop(action, args);
    } else {
      throw new Error(`Unknown command ${action}. Run serpens --help.`);
    }
  } catch (error) {
    console.error(`Serpens: ${error.message}`);
    process.exitCode = error.exitCode ?? 1;
  }
}
