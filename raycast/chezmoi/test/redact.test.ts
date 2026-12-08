import assert from "node:assert/strict";
import { test } from "node:test";
import { MASK, redactDiff } from "../src/lib/redact.ts";
import { matchesAnyPattern, parsePatternList } from "../src/lib/glob.ts";
import { parseTypeList, prepareDiff } from "../src/lib/diff.ts";

test("redacts values after secret-looking keys", () => {
  const diff = [
    "diff --git a/.env b/.env",
    "--- a/.env",
    "+++ b/.env",
    "@@ -1,5 +1,6 @@",
    " HOST=example.com",
    "-API_TOKEN=abc123",
    '+  "apiKey": "sk-live-1",',
    "+password: hunter2",
    "+export GITHUB_TOKEN=ghp_xxx",
    "+author: Alice",
    "+AWS_SECRET_ACCESS_KEY=zzz",
  ].join("\n");
  const { text, redactedLines } = redactDiff(diff);
  const lines = text.split("\n");
  assert.equal(lines[4], " HOST=example.com");
  assert.equal(lines[5], `-API_TOKEN=${MASK}`);
  assert.equal(lines[6], `+  "apiKey": ${MASK},`);
  assert.equal(lines[7], `+password: ${MASK}`);
  assert.equal(lines[8], `+export GITHUB_TOKEN=${MASK}`);
  assert.equal(lines[9], "+author: Alice");
  assert.equal(lines[10], `+AWS_SECRET_ACCESS_KEY=${MASK}`);
  assert.equal(redactedLines, 5);
  assert.equal(lines[0], "diff --git a/.env b/.env");
});

test("redacts PEM bodies and keeps the armor lines", () => {
  const diff = [
    "+-----BEGIN OPENSSH PRIVATE KEY-----",
    "+b3BlbnNzaC1rZXktdjEAAAAABG5vbmUAAAAEbm9uZQAAAAAAAAABAAAAMwAAAAtzc2gtZW",
    "+QyNTUxOQAAACD",
    "+-----END OPENSSH PRIVATE KEY-----",
    "+after",
  ].join("\n");
  const { text, redactedLines } = redactDiff(diff);
  assert.equal(
    text,
    [
      "+-----BEGIN OPENSSH PRIVATE KEY-----",
      `+${MASK}`,
      `+${MASK}`,
      "+-----END OPENSSH PRIVATE KEY-----",
      "+after",
    ].join("\n"),
  );
  assert.equal(redactedLines, 2);
});

test("redacts long hex and base64 strings but not paths or words", () => {
  const hex = "9005d18e0d3d0c8051a86adedcbf89253644332d";
  const b64 = "dGhpcyBpcyBhIHZlcnkgbG9uZyBiYXNlNjQgc3RyaW5nIQ0KQUJDRA0123xYz";
  const { text } = redactDiff(
    [
      `+pin ${hex}`,
      `+blob = ${b64}`,
      "+path /Users/alice/Projects/dotfiles/home/dot_config/very/long/path/name",
      "+some-extremely-long-kebab-case-identifier-without-digits-in-it",
      "+short 0123456789abcdef",
    ].join("\n"),
  );
  const lines = text.split("\n");
  assert.equal(lines[0], `+pin ${MASK}`);
  assert.equal(lines[1].includes(b64), false);
  assert.ok(lines[2].includes("/Users/alice/Projects"));
  assert.ok(lines[3].includes("kebab-case"));
  assert.ok(lines[4].includes("0123456789abcdef"));
});

test("does not touch index lines or hunk headers", () => {
  const line = "index 4dc8baee04acd163b09afbb16de5963b32aeff0e..9005d18e0d3d0c8051a86adedcbf89253644332d 100644";
  assert.equal(redactDiff(line).text, line);
});

test("hidden target globs", () => {
  const home = "/Users/alice";
  const patterns = parsePatternList(" ~/.ssh/**, *.env ,~/.config/secret?.toml,/etc/**");
  assert.equal(matchesAnyPattern("/Users/alice/.ssh/id_ed25519", patterns, home), true);
  assert.equal(matchesAnyPattern("/Users/alice/.ssh", patterns, home), true);
  assert.equal(matchesAnyPattern("/Users/alice/proj/prod.env", patterns, home), true);
  assert.equal(matchesAnyPattern("/Users/alice/.config/secret1.toml", patterns, home), true);
  assert.equal(matchesAnyPattern("/Users/alice/.config/secret12.toml", patterns, home), false);
  assert.equal(matchesAnyPattern("/etc/hosts", patterns, home), true);
  assert.equal(matchesAnyPattern("/Users/alice/.zshrc", patterns, home), false);
  assert.equal(matchesAnyPattern("/Users/alice/.zshrc", [], home), false);
});

test("type lists always include encrypted", () => {
  assert.deepEqual(parseTypeList("", ["encrypted"]).types, ["encrypted"]);
  assert.deepEqual(parseTypeList("scripts, Encrypted", ["encrypted"]).types, ["scripts", "encrypted"]);
  assert.deepEqual(parseTypeList("bogus,files", ["encrypted"]), { types: ["files", "encrypted"], invalid: ["bogus"] });
});

test("prepareDiff decisions", () => {
  const base = { home: "/Users/alice", redact: true, hiddenPatterns: ["*.env"] };
  assert.equal(prepareDiff("+x", "/a/b", { ...base, encrypted: true }).kind, "hidden");
  assert.equal(prepareDiff("+x", "/a/prod.env", base).kind, "hidden");
  assert.equal(prepareDiff("  \n", "/a/b", base).kind, "empty");
  const shown = prepareDiff("+token: abc\n", "/a/b", base);
  assert.equal(shown.kind, "diff");
  if (shown.kind === "diff") {
    assert.equal(shown.redactedLines, 1);
    assert.ok(shown.text.includes(MASK));
  }
  const raw = prepareDiff("+token: abc\n", "/a/b", { ...base, redact: false });
  assert.ok(raw.kind === "diff" && raw.text.includes("abc"));
  const big = prepareDiff(`+${"x".repeat(300_000)}`, "/a/b", base);
  assert.ok(big.kind === "diff" && big.truncated);
});
