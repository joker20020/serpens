// Compare names only. A maintainer must review semantics and platform coverage.
import { readFileSync, readdirSync } from "node:fs";
import { createRequire } from "node:module";
import { join } from "node:path";
import { strict as assert } from "node:assert";

const ts = createRequire(new URL("../packages/api/package.json", import.meta.url))("typescript");
const root = process.argv[2];
assert(root, "Pass the unpacked @tauri-apps/api directory");
const manifest = JSON.parse(readFileSync(join(root, "package.json"), "utf8"));
assert.equal(manifest.name, "@tauri-apps/api");
const names = new Set();
const events = new Set();
const hidden = node => node.getFullText().includes("@ignore") ||
  node.modifiers?.some(m => [ts.SyntaxKind.PrivateKeyword, ts.SyntaxKind.ProtectedKeyword].includes(m.kind));

for (const file of readdirSync(root, { recursive: true })) {
  if (!file.endsWith(".d.ts") || file === "index.d.ts") continue;
  const module = file.split(/[.\\/]/)[0];
  const source = ts.createSourceFile(file, readFileSync(join(root, file), "utf8"), ts.ScriptTarget.Latest, true);
  for (const node of source.statements) {
    if (ts.isEnumDeclaration(node) && node.name.text === "TauriEvent") {
      for (const value of node.members) events.add(value.name.getText());
    }
    // menu/base.d.ts provides internal helpers. Its base class has inherited public accessors.
    if (ts.isFunctionDeclaration(node) && !hidden(node) && !file.endsWith("base.d.ts")) {
      names.add(module + "." + node.name.text);
    }
    if (!ts.isClassDeclaration(node)) continue;
    for (const member of node.members) {
      if (hidden(member)) continue;
      const prefix = module + "." + node.name.text + ".";
      if (ts.isConstructorDeclaration(member)) names.add(prefix + "constructor");
      if (ts.isMethodDeclaration(member) || ts.isGetAccessorDeclaration(member) || ts.isSetAccessorDeclaration(member)) {
        names.add(prefix + member.name.getText());
      }
    }
  }
}

const doc = readFileSync(new URL("../docs/tauri-api-index.md", import.meta.url), "utf8");
const listed = [];
const counts = new Map();
for (const [, owner, status, row] of doc.matchAll(/^\| `([^`]+)` \| (对应|受限|缺失|移动端) \| (.+) \|$/gm)) {
  for (const [, member] of row.matchAll(/`([^`]+)`/g)) {
    listed.push(owner + "." + member);
    counts.set(status, (counts.get(status) ?? 0) + 1);
  }
}
assert.deepEqual(listed.sort(), [...names].sort(), "Update the API rows, including additions and removals");
const eventRows = doc.split("## 内置事件")[1];
assert.deepEqual([...eventRows.matchAll(/\b[A-Z]+_[A-Z_]+\b/g)].map(match => match[0]).sort(), [...events].sort());
assert(doc.includes("@tauri-apps/api " + manifest.version), "Review the baseline version");
assert(doc.includes("共 " + names.size + " 个名称"));
for (const [status, count] of counts) {
  const label = { 对应: "有对应", 移动端: "为移动端" }[status] ?? status;
  assert(doc.includes(count + " 个" + label), "Update the " + status + " count");
}
console.log(manifest.version, names.size, "API entries,", events.size, "events", Object.fromEntries(counts));
