import { createRequire } from "node:module";
import { resolve } from "node:path";

const { version } = createRequire(import.meta.url)("../package.json");

export function generatorArguments(input, env = process.env) {
  const forwarded = [];
  let wheel = env.SERPENS_FRAMEWORK_WHEEL;
  let cli = env.SERPENS_NPM_CLI;
  let api = env.SERPENS_NPM_API;
  for (let index = 0; index < input.length; index += 1) {
    const argument = input[index];
    const [name] = argument.split("=", 1);
    if (name !== "--framework-wheel" && name !== "--npm-cli" && name !== "--npm-api") {
      forwarded.push(argument);
      continue;
    }
    const value = argument === name ? input[++index] : argument.slice(name.length + 1);
    if (!value || value.startsWith("--")) {
      throw new Error(`${name} requires a value.`);
    }
    if (name === "--framework-wheel") {
      wheel = value;
    } else if (name === "--npm-api") {
      api = value;
    } else {
      cli = value;
    }
  }
  const source = wheel ? resolve(wheel) : `serpens-desktop==${version}`;
  if (wheel) forwarded.push("--framework-wheel", source);
  if (cli) forwarded.push("--npm-cli", cli);
  if (api) forwarded.push("--npm-api", api);
  return ["tool", "run", "--from", source, "serpens", "init", ...forwarded];
}
