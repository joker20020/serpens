import assert from "node:assert/strict";
import { mkdirSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import test from "node:test";
import { stageAssets } from "../src/assets.mjs";

function frontendFixture(t) {
  const root = mkdtempSync(join(tmpdir(), "serpens-npm-"));
  t.after(() => rmSync(root, { recursive: true }));
  const dist = join(root, "dist");
  const desktop = join(root, "src-serpens");
  mkdirSync(dist);
  mkdirSync(desktop);
  const html = '<!doctype html><html><head><script type="module" src="/assets/default.js"></script></head><body><div id="app"></div></body></html>';
  writeFileSync(join(dist, "index.html"), html);
  return { dist, desktop, html };
}

test("stages the official frontend output with the current mode policy and shared bridge", (t) => {
  const { dist, desktop, html } = frontendFixture(t);
  writeFileSync(join(dist, "old.js"), "old");
  stageAssets(dist, desktop, "brownfield");
  const brownfield = join(desktop, "brownfield");
  const staged = readFileSync(join(brownfield, "index.html"), "utf8");
  assert.match(staged, /frame-src 'none'/);
  assert.match(staged, /https:\/\/sdk\.serpens\.invalid\/desktop\.js/);
  assert.match(staged, /\/assets\/default\.js/);
  assert.equal(readFileSync(join(dist, "index.html"), "utf8"), html);

  rmSync(join(dist, "old.js"));
  writeFileSync(join(dist, "new.js"), "new");
  stageAssets(dist, desktop, "brownfield");
  assert.throws(() => readFileSync(join(brownfield, "old.js")), { code: "ENOENT" });
  assert.equal(readFileSync(join(brownfield, "new.js"), "utf8"), "new");

  stageAssets(dist, desktop, "isolation");
  assert.match(
    readFileSync(join(desktop, "isolation", "index.html"), "utf8"),
    /frame-src https:\/\/isolation\.serpens\.invalid/,
  );
});

test("stages the shared startup page and permits its SDK resources in both modes", (t) => {
  const { dist, desktop, html } = frontendFixture(t);
  const sdk = join(desktop, "sdk");
  mkdirSync(sdk);
  const startup = '<aside id="serpens-startup"><img src="https://sdk.serpens.invalid/serpens.png"></aside>';
  writeFileSync(join(sdk, "startup.html"), startup);
  for (const mode of ["brownfield", "isolation"]) {
    stageAssets(dist, desktop, mode);
    const staged = readFileSync(join(desktop, mode, "index.html"), "utf8");
    assert.ok(staged.includes(`<body>\n${startup}`));
    assert.match(staged, /href="https:\/\/sdk\.serpens\.invalid\/startup\.css"/);
    assert.match(staged, /style-src 'self' 'unsafe-inline' https:\/\/sdk\.serpens\.invalid/);
    assert.match(staged, /img-src 'self' data: https:\/\/sdk\.serpens\.invalid/);
    assert.match(staged, /<div id="app"><\/div>/);
  }
  assert.equal(readFileSync(join(dist, "index.html"), "utf8"), html);
});

test("preserves handwritten mode assets and leaves a previous build usable on failure", (t) => {
  const { dist, desktop } = frontendFixture(t);
  const handwritten = join(desktop, "isolation");
  mkdirSync(handwritten);
  writeFileSync(join(handwritten, "index.html"), "handwritten");
  assert.throws(() => stageAssets(dist, desktop, "isolation"), /generated directory/);
  assert.equal(readFileSync(join(handwritten, "index.html"), "utf8"), "handwritten");

  stageAssets(dist, desktop, "brownfield");
  const generated = join(desktop, "brownfield", "index.html");
  const previous = readFileSync(generated, "utf8");
  writeFileSync(join(dist, "index.html"), "<html><body>missing head</body></html>");
  assert.throws(() => stageAssets(dist, desktop, "brownfield"), /<head>/);
  assert.equal(readFileSync(generated, "utf8"), previous);
});
