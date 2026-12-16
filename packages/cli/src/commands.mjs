import { spawnSync } from "node:child_process";
import { existsSync, readFileSync, realpathSync } from "node:fs";
import { basename, dirname, join, resolve } from "node:path";
import { parseArgs } from "node:util";
import { stageAssets } from "./assets.mjs";

export function execute(command, args, { cwd, env = process.env, capture = false } = {}) {
  const result = spawnSync(command, args, {
    cwd,
    env,
    encoding: "utf8",
    stdio: capture ? ["inherit", "pipe", "inherit"] : "inherit",
  });
  if (result.error?.code === "ENOENT" && command === "uv") {
    throw new Error("uv is required. Install it from https://docs.astral.sh/uv/getting-started/installation/.");
  }
  if (result.error) throw result.error;
  if (result.status !== 0) {
    const error = new Error(`${command} exited with ${result.signal ?? result.status}.`);
    error.exitCode = result.status ?? (result.signal === "SIGINT" ? 130 : 1);
    throw error;
  }
  return result.stdout;
}

function projectAt(path) {
  if (existsSync(join(path, "src-serpens", "serpens.toml"))) {
    return { desktop: realpathSync(join(path, "src-serpens")), root: path };
  }
  if (existsSync(join(path, "serpens.toml"))) {
    return { desktop: realpathSync(path), root: basename(path) === "src-serpens" ? dirname(path) : path };
  }
  return null;
}

function findProject(explicit, cwd) {
  if (explicit) {
    const result = projectAt(resolve(cwd, explicit));
    if (result) return result;
    throw new Error(`No Serpens project at ${resolve(cwd, explicit)}.`);
  }
  for (let path = cwd; ; path = dirname(path)) {
    const result = projectAt(path);
    if (result) return result;
    if (path === dirname(path)) {
      throw new Error("No Serpens project found. Run this command in a project or pass --project.");
    }
  }
}

function buildFrontend(root) {
  const metadata = JSON.parse(readFileSync(join(root, "package.json"), "utf8").replace(/^\uFEFF/, ""));
  if (!metadata.scripts?.build) {
    throw new Error("package.json needs a build script that generates the frontend index.html.");
  }
  if (process.env.npm_execpath?.endsWith("npm-cli.js")) {
    execute(process.execPath, [process.env.npm_execpath, "run", "build"], { cwd: root });
  } else if (process.platform === "win32") {
    // The Windows command is constant. Paths go through cwd, and arguments never enter the shell.
    execute(process.env.ComSpec ?? "cmd.exe", ["/d", "/s", "/c", "npm.cmd run build"], { cwd: root });
  } else {
    execute("npm", ["run", "build"], { cwd: root });
  }
}

export function projectArguments(args, cwd) {
  const parsed = parseArgs({
    args,
    strict: false,
    allowPositionals: true,
    tokens: true,
    options: {
      project: { type: "string" },
      mode: { type: "string" },
      output: { type: "string" },
      compiler: { type: "string" },
    },
  });
  const skip = new Set();
  for (const token of parsed.tokens) {
    if (token.kind !== "option" || !["project", "output", "compiler"].includes(token.name)) continue;
    if (!token.value || token.value.startsWith("--")) {
      throw new Error(`--${token.name} requires a path.`);
    }
    skip.add(token.index);
    if (!token.inlineValue) skip.add(token.index + 1);
  }
  const { project, mode, output, compiler } = parsed.values;
  if (mode !== undefined && mode !== "brownfield" && mode !== "isolation") {
    throw new Error("--mode must be brownfield or isolation.");
  }
  const forwarded = args.filter((_, index) => !skip.has(index));
  if (compiler) {
    const path = /[\\/]/.test(compiler) || existsSync(resolve(cwd, compiler));
    forwarded.push("--compiler", path ? resolve(cwd, compiler) : compiler);
  }
  return { project, mode, output: output && resolve(cwd, output), forwarded };
}

export function pluginArguments(args, { desktop, root, cwd }) {
  return args.map((argument) => {
    if (!argument.toLowerCase().endsWith(".whl")) return argument;
    const candidates = [cwd, root, desktop].map((directory) => resolve(directory, argument));
    return candidates.find((candidate) => existsSync(candidate)) ?? candidates[0];
  });
}

export function runDesktop(action, args, cwd = process.cwd()) {
  const { project, mode, output, forwarded } = projectArguments(args, cwd);
  const { desktop, root } = findProject(project, cwd);
  const interpreter = join(desktop, ".venv", ...(
    process.platform === "win32" ? ["Scripts", "python.exe"] : ["bin", "python"]
  ));
  if (!existsSync(interpreter) || !existsSync(join(desktop, "uv.lock"))) {
    const ubuntu = process.platform === "linux"
      ? " For a new Ubuntu environment, first run uv venv --python /usr/bin/python3 --system-site-packages."
      : "";
    throw new Error(`Run uv sync in ${desktop} to prepare .venv and uv.lock.${ubuntu}`);
  }
  if (action === "icon") {
    if (forwarded.length !== 1) throw new Error("icon needs one source image.");
    execute(interpreter, ["-I", "-m", "serpens", "icon", resolve(cwd, forwarded[0]),
      "--output", output ?? join(desktop, "icons")], {cwd: desktop});
    return;
  }
  if (action === "plugin") {
    execute(interpreter, ["-I", "-m", "serpens", action, ...pluginArguments(forwarded, { desktop, root, cwd })],
      { cwd: desktop });
    return;
  }
  if (action !== "doctor") {
    const settings = JSON.parse(execute(interpreter, [
      "-I", "-c",
      "import json, sys; from pathlib import Path; from serpens.config import ProjectConfig; " +
        "print(json.dumps(ProjectConfig.load(Path.cwd(), mode=sys.argv[1] or None).frontend_settings()))",
      mode ?? "",
    ], { cwd: desktop, capture: true }));
    if (action === "dev" && forwarded.includes("--hmr")) {
      return import("./dev.mjs").then(({runVite}) => runVite({root, desktop, interpreter, settings,
        forwarded: forwarded.filter(arg => arg !== "--hmr")}));
    }
    if (existsSync(join(root, "package.json"))) {
      buildFrontend(root);
      stageAssets(join(root, settings.frontendDist), desktop, settings);
    }
    if (action === "build" || output) {
      forwarded.push("--output", output ?? join(root, settings.outputDir));
    }
  }
  execute(interpreter, ["-I", "-m", "serpens", action, ...forwarded], { cwd: desktop });
}
