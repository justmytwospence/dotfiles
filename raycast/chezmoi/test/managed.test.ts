import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";
import { countByKind, matchesType, parseManaged, parseSourceAttributes } from "../src/lib/managed.ts";

const fixture = readFileSync(new URL("./fixtures/managed.json", import.meta.url), "utf8");
const dirs = new Set([
  "/Users/alice/Projects/dotfiles/home/dot_agents",
  "/Users/alice/Projects/dotfiles/home/dot_agents/skills/agent-access",
]);
const isDirectory = (path: string) => dirs.has(path);

test("source attributes from names", () => {
  const a = parseSourceAttributes("encrypted_private_bluesky-app-password.age");
  assert.equal(a.encrypted, true);
  assert.equal(a.private, true);
  assert.equal(a.template, false);
  const s = parseSourceAttributes("run_onchange_after_21-pi-models.sh.tmpl");
  assert.deepEqual([s.script, s.onchange, s.after, s.template, s.once], [true, true, true, true, false]);
  const m = parseSourceAttributes("modify_config.toml");
  assert.equal(m.modify, true);
  const e = parseSourceAttributes("executable_private_dot_x");
  assert.deepEqual([e.executable, e.private], [true, true]);
  // dot_ ends the attribute list: what follows is the name.
  assert.equal(parseSourceAttributes("dot_private_thing").private, false);
  assert.equal(parseSourceAttributes("symlink_AGENTS.md").symlink, true);
});

test("parses the real managed fixture", () => {
  const entries = parseManaged(fixture, isDirectory);
  const byName = new Map(entries.map((e) => [e.name, e]));
  assert.equal(byName.get(".Brewfile")?.kind, "file");
  assert.equal(byName.get(".Brewfile")?.attributes.template, true);
  assert.equal(byName.get(".agents")?.kind, "dir");
  assert.equal(byName.get(".chezmoiscripts/21-pi-models.sh")?.kind, "script");
  assert.ok(byName.get(".chezmoiscripts/21-pi-models.sh")?.tags.includes("run on change"));
  assert.equal(byName.get(".config/pi-sidebar/bluesky-app-password")?.attributes.encrypted, true);
  assert.equal(byName.get(".config/opencode/AGENTS.md")?.kind, "symlink");
  assert.equal(byName.get(".pi/agent/settings.json")?.attributes.modify, true);
  assert.equal(byName.get(".config/edamame/config.toml")?.attributes.modify, true);
  assert.equal(byName.get(".agents")?.target, "/Users/alice/.agents");
  assert.deepEqual(
    entries.map((e) => e.name),
    [...entries.map((e) => e.name)].sort((a, b) => a.localeCompare(b)),
  );
});

test("type filters and counts", () => {
  const entries = parseManaged(fixture, isDirectory);
  assert.ok(entries.filter((e) => matchesType(e, "encrypted")).every((e) => e.attributes.encrypted));
  assert.ok(entries.filter((e) => matchesType(e, "scripts")).length >= 3);
  assert.equal(entries.filter((e) => matchesType(e, "all")).length, entries.length);
  const counts = countByKind(entries);
  assert.equal(counts.file + counts.dir + counts.symlink + counts.script, entries.length);
});

test("entries without a source (externals) and bad input", () => {
  const entries = parseManaged(JSON.stringify({ ".ext": { absolute: "/x/.ext" } }), () => false);
  assert.equal(entries[0].kind, "file");
  assert.ok(entries[0].tags.includes("external"));
  assert.throws(() => parseManaged("nope", () => false), /valid JSON/);
  assert.throws(() => parseManaged("[]", () => false), /JSON object/);
});
