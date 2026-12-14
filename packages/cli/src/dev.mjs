import { spawn, spawnSync } from "node:child_process";
import { createRequire } from "node:module";
import { mkdirSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { join, resolve } from "node:path";
import { pathToFileURL } from "node:url";
import { withBridge } from "./assets.mjs";

// Run a project-owned Vite instance and a disposable desktop snapshot. The WebView
// retains its virtual origin and the isolation frame never loads development code.
export async function runVite({root, desktop, interpreter, settings, forwarded}) {
  const project = createRequire(join(root, "package.json"));
  const { createServer } = await import(pathToFileURL(project.resolve("vite")).href);
  const host = "127.0.0.1";
  const server = await createServer({
    root, server: {host, open: false, cors: {origin: [settings.appOrigin]}, hmr: {host}},
    clearScreen: false,
  });
  const staging = join(desktop, ".serpens");
  mkdirSync(staging, {recursive: true});
  const temp = mkdtempSync(join(staging, "hmr-"));
  try {
    await server.listen();
    const address = server.httpServer.address();
    if (!address || address.address !== host) throw new Error("Vite must bind to IPv4 loopback");
    const origin = "http://" + host + ":" + address.port;
    const snapshot = join(temp, "desktop");
    const copy = spawnSync(interpreter, ["-I", "-c",
      "from pathlib import Path; import sys; from serpens.bundle import copy_project; copy_project(Path.cwd(),Path(sys.argv[1]))",
      snapshot], {cwd: desktop, stdio: "inherit"});
    if (copy.status !== 0) throw new Error("Could not stage development assets");
    // Reuse the parent project's uv environment, never create a nested virtualenv.
    rmSync(join(snapshot, "pyproject.toml"), {force: true});
    const destination = join(snapshot, settings.mode);
    mkdirSync(destination, {recursive: true});
    const source = readFileSync(resolve(root, "index.html"), "utf8");
    let html = await server.transformIndexHtml("/index.html", source);
    let index = 0;
    // Vite's refresh preamble is an inline module. Keep script-src free of unsafe-inline.
    html = html.replace(/<script\b([^>]*)>([\s\S]*?)<\/script>/gi, (tag, attrs, code) => {
      if (!code.trim() || /\bsrc\s*=/i.test(attrs)) return tag;
      const name = "dev-" + (++index) + ".js";
      writeFileSync(join(destination, name), code.replace(/(["'])\/(?!\/)/g, "$1" + origin + "/"));
      return '<script' + attrs + ' src="./' + name + '"></script>';
    });
    html = html.replace(/(\b(?:src|href)=["'])\/(?!\/)/gi, "$1" + origin + "/");
    const startup = readFileSync(join(desktop, "sdk", "startup.html"), "utf8");
    writeFileSync(join(destination, "index.html"), withBridge(html, settings, startup, origin));
    const child = spawn(interpreter, ["-I", "-m", "serpens", "dev", ...forwarded, "--project", snapshot, "--dev-profile", join(staging, "desktop")],
      {cwd: desktop, stdio: "inherit"});
    const interrupt = () => child.kill();
    process.once("SIGINT", interrupt);
    try {
      await new Promise((done, fail) => {
        child.once("error", fail);
        child.once("exit", (code) => code === 0 ? done() : fail(new Error("Development host exited with " + code)));
      });
    } finally {
      process.off("SIGINT", interrupt);
    }
  } finally {
    await server.close();
    rmSync(temp, {recursive: true, force: true, maxRetries: 5});
  }
}
