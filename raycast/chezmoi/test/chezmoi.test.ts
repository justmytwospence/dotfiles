import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";
import {
  assertAllowedArgs,
  buildApplyArgs,
  buildDiffArgs,
  buildUpdateArgs,
  parseInfo,
  parseVersion,
} from "../src/lib/chezmoi.ts";
import { parseGitStatus, parseLastCommit, updateWarnings } from "../src/lib/git.ts";
import { formatDuration, fence, normalizeOutput, tildify } from "../src/lib/format.ts";
import { runCapture, spawnStreaming } from "../src/lib/exec.ts";

const fixture = (name: string) => readFileSync(new URL(`./fixtures/${name}`, import.meta.url), "utf8");

test("version", () => {
  assert.deepEqual(parseVersion(fixture("version.txt")), {
    version: "v2.74.2",
    commit: "5ce0079b6764d60ebd33da086be76570f0aee29f",
    date: "2026-11-22T23:31:45Z",
  });
  assert.equal(parseVersion("garbage"), undefined);
});

test("info picks only safe keys from chezmoi data", () => {
  const info = parseInfo(
    JSON.stringify({
      chezmoi: {
        hostname: "laptop",
        os: "darwin",
        arch: "arm64",
        sourceDir: "/s",
        workingTree: "/w",
        configFile: "/c",
        username: "alice",
        uid: "501",
      },
      secretToken: "hunter2",
      host: "laptop",
    }),
  );
  assert.deepEqual(info, {
    hostname: "laptop",
    os: "darwin",
    arch: "arm64",
    sourceDir: "/s",
    workingTree: "/w",
    configFile: "/c",
  });
  assert.ok(!JSON.stringify(info).includes("hunter2"));
  assert.equal(parseInfo("{}").hostname, undefined);
});

test("git status", () => {
  const state = parseGitStatus(fixture("git-status.txt"));
  assert.deepEqual(state, {
    branch: "main",
    detached: false,
    oid: "0123456789abcdef0123456789abcdef01234567",
    upstream: "origin/main",
    ahead: 2,
    behind: 1,
    dirty: 3,
    untracked: 1,
    conflicted: 1,
  });
  const warnings = updateWarnings(state);
  assert.equal(warnings.length, 3);
  assert.ok(warnings.some((w) => w.includes("merge conflicts")));
  const detached = parseGitStatus("# branch.oid abc\n# branch.head (detached)\n");
  assert.equal(detached.detached, true);
  assert.ok(updateWarnings(detached)[0].includes("detached"));
  assert.ok(updateWarnings(parseGitStatus("# branch.oid abc\n# branch.head main\n"))[0].includes("no upstream"));
});

test("last commit", () => {
  assert.deepEqual(parseLastCommit("abc1234\x1ffix: thing\x1f2026-12-07T10:00:00-08:00\x1fAlice\n"), {
    hash: "abc1234",
    subject: "fix: thing",
    date: "2026-12-07T10:00:00-08:00",
    author: "Alice",
  });
  assert.equal(parseLastCommit(""), undefined);
});

test("allowed argument guard", () => {
  for (const args of [
    ["status"],
    ["--version"],
    buildApplyArgs({ excludeScripts: false }),
    buildApplyArgs({ excludeScripts: true, target: "/x" }),
    buildUpdateArgs({ excludeScripts: true }),
    buildDiffArgs("/x", ["encrypted"]),
    ["git", "--", "status", "--porcelain=v2"],
    ["git", "--", "log", "-1"],
  ]) {
    assert.doesNotThrow(() => assertAllowedArgs(args), args.join(" "));
  }
  for (const args of [
    ["apply", "--no-tty", "--force"],
    ["apply", "--no-tty", "--force=true"],
    ["apply"],
    ["update"],
    ["update", "--no-tty", "--interactive"],
    ["add", "/x"],
    ["re-add"],
    ["forget", "/x"],
    ["destroy", "/x"],
    ["purge"],
    ["state", "reset"],
    ["init"],
    ["cat", "/x"],
    ["decrypt", "/x"],
    ["git", "--", "push"],
    ["git", "--", "reset", "--hard"],
    ["git", "status"],
    [],
  ]) {
    assert.throws(() => assertAllowedArgs(args), undefined, args.join(" "));
  }
  // A target that looks like a flag after -- is not a flag.
  assert.doesNotThrow(() => assertAllowedArgs(["apply", "--no-tty", "--", "--force"]));
});

test("built arguments", () => {
  assert.deepEqual(buildApplyArgs({ excludeScripts: false }), ["apply", "--no-tty"]);
  assert.deepEqual(buildApplyArgs({ excludeScripts: true, target: "/a b" }), [
    "apply",
    "--no-tty",
    "--exclude=scripts",
    "--",
    "/a b",
  ]);
  assert.deepEqual(buildUpdateArgs({ excludeScripts: false }), ["update", "--no-tty"]);
  assert.deepEqual(buildDiffArgs("/t", ["encrypted", "scripts"]), [
    "diff",
    "--no-pager",
    "--color=false",
    "--use-builtin-diff",
    "--exclude=encrypted,scripts",
    "--",
    "/t",
  ]);
});

test("formatting helpers", () => {
  assert.equal(formatDuration(999), "0s");
  assert.equal(formatDuration(65_000), "1m 05s");
  assert.equal(tildify("/Users/a/x", "/Users/a"), "~/x");
  assert.equal(tildify("/Users/ab/x", "/Users/a"), "/Users/ab/x");
  assert.equal(normalizeOutput("\u001b[32mok\u001b[0m\nprogress 10%\rprogress 100%\nend"), "ok\nprogress 100%\nend");
  assert.equal(fence("a ``` b"), "````\na ``` b\n````");
});

test("process runner captures output, exit codes, spawn errors and kills on abort", async () => {
  const env = { PATH: "/usr/bin:/bin" };
  const ok = await runCapture("/bin/sh", ["-c", "echo out; echo err >&2; exit 3"], { env });
  assert.deepEqual([ok.code, ok.stdout, ok.stderr], [3, "out\n", "err\n"]);
  const missing = await runCapture("/nonexistent/binary", [], { env });
  assert.ok(missing.spawnError);
  const timed = await runCapture("/bin/sh", ["-c", "sleep 30"], { env, timeoutMs: 100 });
  assert.equal(timed.timedOut, true);
  const chunks: string[] = [];
  const handle = spawnStreaming("/bin/sh", ["-c", "echo first; sleep 30"], { env }, (c) => chunks.push(c));
  await new Promise((resolve) => setTimeout(resolve, 300));
  handle.kill();
  const result = await handle.done;
  assert.equal(result.signal, "SIGTERM");
  assert.ok(chunks.join("").includes("first"));
});
