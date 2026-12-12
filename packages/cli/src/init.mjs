import { resolve } from "node:path";
import { parseArgs } from "node:util";
import { execute } from "./commands.mjs";

export function initDesktop(args, version) {
  const { values, positionals } = parseArgs({
    args,
    allowPositionals: true,
    options: {
      "framework-wheel": { type: "string" },
      "npm-cli": { type: "string" },
      "desktop-only": { type: "boolean" },
      template: { type: "string" },
    },
  });
  if (positionals.length > 1) throw new Error("init accepts one project directory.");
  const localWheel = values["framework-wheel"] ?? process.env.SERPENS_FRAMEWORK_WHEEL;
  const source = localWheel ? resolve(localWheel) : `serpens-desktop==${version}`;
  const forwarded = [positionals[0] ?? ".", "--desktop-only"];
  if (localWheel) forwarded.push("--framework-wheel", source);
  if (values.template) forwarded.push("--template", values.template);
  const cli = values["npm-cli"] ?? process.env.SERPENS_NPM_CLI;
  if (cli) forwarded.push("--npm-cli", cli);
  execute("uv", ["tool", "run", "--from", source, "serpens", "init", ...forwarded]);
}
