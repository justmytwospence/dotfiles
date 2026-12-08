import assert from "node:assert/strict";
import { test } from "node:test";
import { commandLine, shellQuote } from "../src/lib/format.ts";
import { planTerminalLaunch, shellCommandLine, terminalKind } from "../src/lib/terminal.ts";

const ghostty = { name: "Ghostty", path: "/Applications/Ghostty.app", bundleId: "com.mitchellh.ghostty" };

test("shell quoting", () => {
  assert.equal(shellQuote("plain-1.0/x"), "plain-1.0/x");
  assert.equal(shellQuote("it's"), `'it'\\''s'`);
  assert.equal(shellQuote(""), "''");
  assert.equal(commandLine(["echo", "a b", "$(x)"]), "echo 'a b' '$(x)'");
});

test("detects terminal apps", () => {
  assert.equal(terminalKind(ghostty), "ghostty");
  assert.equal(terminalKind({ name: "Terminal", bundleId: "com.apple.Terminal" }), "terminal");
  assert.equal(terminalKind({ name: "iTerm" }), "iterm");
  assert.equal(terminalKind({ name: "Warp" }), "other");
  assert.equal(terminalKind(undefined), "other");
});

test("Ghostty launches argv directly with open -na", () => {
  const plan = planTerminalLaunch({
    app: ghostty,
    argv: ["/Users/a/repo/bin/land", "my branch"],
    cwd: "/Users/a/repo",
    env: { PATH: "/opt/homebrew/bin:/usr/bin", FOO: "bar baz" },
  });
  assert.equal(plan.kind, "exec");
  if (plan.kind !== "exec") return;
  assert.equal(plan.file, "/usr/bin/open");
  assert.deepEqual(plan.args, [
    "-na",
    "/Applications/Ghostty.app",
    "--args",
    "--working-directory=/Users/a/repo",
    "--wait-after-command=true",
    "-e",
    "/usr/bin/env",
    "PATH=/opt/homebrew/bin:/usr/bin",
    "FOO=bar baz",
    "/Users/a/repo/bin/land",
    "my branch",
  ]);
});

test("Ghostty without cwd or env", () => {
  const plan = planTerminalLaunch({ app: { name: "Ghostty" }, argv: ["zsh", "-l"] });
  assert.ok(plan.kind === "exec");
  if (plan.kind === "exec")
    assert.deepEqual(plan.args, ["-na", "Ghostty", "--args", "--wait-after-command=true", "-e", "zsh", "-l"]);
});

test("Terminal.app passes a quoted command line as an AppleScript argument", () => {
  const plan = planTerminalLaunch({
    app: { name: "Terminal", bundleId: "com.apple.Terminal" },
    argv: ["git", "commit", "-m", 'it\'s "quoted"'],
    cwd: "/Users/a/My Repo",
    env: { X: "1" },
  });
  assert.ok(plan.kind === "exec");
  if (plan.kind !== "exec") return;
  assert.equal(plan.file, "/usr/bin/osascript");
  const line = plan.args[plan.args.length - 1];
  assert.equal(line, `cd '/Users/a/My Repo' && env X=1 git commit -m 'it'\\''s "quoted"'`);
  // The command never appears inside the AppleScript source.
  assert.ok(plan.args.filter((_, i) => i % 2 === 1 && i < plan.args.length - 1).every((s) => !s.includes("commit")));
  assert.ok(plan.args.includes("do script (item 1 of argv)"));
});

test("iTerm uses write text", () => {
  const plan = planTerminalLaunch({ app: { name: "iTerm", bundleId: "com.googlecode.iterm2" }, argv: ["ls"] });
  assert.ok(plan.kind === "exec" && plan.args.some((a) => a.includes("write text (item 1 of argv)")));
});

test("unsupported terminals fall back to the clipboard", () => {
  const plan = planTerminalLaunch({ app: { name: "Warp" }, argv: ["ls", "a b"], cwd: "/x" });
  assert.deepEqual(plan, {
    kind: "clipboard",
    text: "cd /x && ls 'a b'",
    reason: "Warp cannot be scripted, so the command was copied instead.",
  });
  assert.equal(shellCommandLine({ argv: ["ls"] }), "ls");
});
