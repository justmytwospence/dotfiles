import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";
import { groupDoctor, parseDoctor, summarizeDoctor } from "../src/lib/doctor.ts";

const fixture = readFileSync(new URL("./fixtures/doctor.txt", import.meta.url), "utf8");

test("parses the real doctor table", () => {
  const rows = parseDoctor(fixture);
  assert.ok(rows.length > 30);
  assert.deepEqual(rows[0], {
    result: "ok",
    check: "version",
    message:
      "v2.74.2, commit 5ce0079b6764d60ebd33da086be76570f0aee29f, built at 2026-11-22T23:31:45Z, built by Homebrew",
  });
  const warning = rows.find((r) => r.check === "source-dir");
  assert.equal(warning?.result, "warning");
  assert.equal(warning?.message, "~/Projects/dotfiles is a git working tree (dirty)");
  assert.equal(rows.find((r) => r.check === "pinentry-command")?.message, "not set");
});

test("groups and summarizes, including error and failed rows", () => {
  const rows = parseDoctor(`RESULT  CHECK MESSAGE
ok  a fine
failed  b broken thing
error  c   bad
info d
warning e careful`);
  assert.deepEqual(
    groupDoctor(rows).map((g) => g.result),
    ["failed", "error", "warning", "info", "ok"],
  );
  assert.equal(rows.find((r) => r.check === "d")?.message, "");
  assert.deepEqual(summarizeDoctor(rows), { failed: 1, error: 1, warning: 1, info: 1, ok: 1 });
});

test("ignores the header and unrelated lines", () => {
  assert.deepEqual(parseDoctor("RESULT CHECK MESSAGE\nchezmoi: something went wrong\n"), []);
});
