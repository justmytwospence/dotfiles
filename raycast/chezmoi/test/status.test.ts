import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";
import { countApplicable, describeStatus, groupBySection, parseStatus } from "../src/lib/status.ts";

const fixture = readFileSync(new URL("./fixtures/status.txt", import.meta.url), "utf8");

test("parses the real status fixture", () => {
  const entries = parseStatus(fixture);
  assert.equal(entries.length, 2);
  assert.deepEqual(
    entries.map((e) => [e.code, e.path, e.section, e.label]),
    [
      ["MM", "/Users/alice/.pi/agent/settings.json", "conflict", "Modified locally, differs from source"],
      [" R", "/Users/alice/.chezmoiscripts/21-pi-models.sh", "scripts", "Script will run"],
    ],
  );
});

test("labels every single-column combination", () => {
  assert.equal(describeStatus(" ", "A"), "Will be created");
  assert.equal(describeStatus(" ", "D"), "Will be removed");
  assert.equal(describeStatus(" ", "M"), "Will update");
  assert.equal(describeStatus(" ", "R"), "Script will run");
  assert.equal(describeStatus("M", " "), "Modified locally, matches source");
  assert.equal(describeStatus("D", " "), "Deleted locally, matches source");
  assert.equal(describeStatus("D", "A"), "Deleted locally, will be recreated");
  assert.equal(describeStatus("A", "M"), "Created locally, will update");
});

test("groups into ordered sections and counts applicable entries", () => {
  const entries = parseStatus(["MM /a", " M /b", "M  /c", " A /d", " R /e", "DA /f"].join("\n"));
  const groups = groupBySection(entries);
  assert.deepEqual(
    groups.map((g) => [g.section, g.entries.map((e) => e.path)]),
    [
      ["conflict", ["/a", "/f"]],
      ["pending", ["/b", "/d"]],
      ["scripts", ["/e"]],
      ["local", ["/c"]],
    ],
  );
  assert.equal(countApplicable(entries), 5);
  assert.equal(entries.find((e) => e.path === "/c")?.applicable, false);
});

test("ignores noise and keeps spaces in paths", () => {
  const entries = parseStatus("warning: something\n\n M /Users/alice/My Documents/file name.txt\nxx /bad\n");
  assert.equal(entries.length, 1);
  assert.equal(entries[0].path, "/Users/alice/My Documents/file name.txt");
});
