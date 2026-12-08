import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";
import {
  COMMAND_ICONS,
  EXAMPLE_COMMANDS,
  buildInvocation,
  confirmMessage,
  parseCommandsConfig,
  parseOptionLines,
  substitute,
  tokensIn,
  validateValues,
} from "../src/lib/commands.ts";
import type { CustomCommand } from "../src/lib/commands.ts";

const real = readFileSync(new URL("./fixtures/dotfiles-commands.json", import.meta.url), "utf8");

function parseOk(text: string) {
  const result = parseCommandsConfig(text);
  assert.equal(result.ok, true, result.ok ? "" : result.errors.join("\n"));
  if (!result.ok) throw new Error("unreachable");
  return result.config;
}

function errorsOf(value: unknown): string[] {
  const result = parseCommandsConfig(JSON.stringify(value));
  assert.equal(result.ok, false);
  return result.ok ? [] : result.errors;
}

const base = { id: "a", title: "A", argv: ["echo"], mode: "output" };

test("the real dotfiles config validates", () => {
  const config = parseOk(real);
  assert.deepEqual(
    config.commands.map((c) => c.id),
    ["check", "test", "converge", "land", "nuc-status", "raycast-setup"],
  );
  const converge = config.commands.find((c) => c.id === "converge");
  assert.equal(converge?.arguments[0].optional, true);
  assert.equal(converge?.mode, "terminal");
  assert.equal(config.commands.find((c) => c.id === "land")?.destructive, true);
});

test("the bundled example validates", () => {
  const config = parseOk(EXAMPLE_COMMANDS);
  assert.ok(config.commands.length >= 3);
});

test("top-level keys starting with _ are ignored, others are rejected", () => {
  assert.equal(parseCommandsConfig(JSON.stringify({ _comment: "hi", _other: 1, commands: [] })).ok, true);
  const errors = errorsOf({ commands: [], extra: 1 });
  assert.match(errors[0], /unknown key "extra"/);
  // The leniency is top-level only.
  assert.match(errorsOf({ commands: [{ ...base, _comment: "x" }] })[0], /unknown key "_comment"/);
});

test("every allowed icon exists in the Raycast Icon enum", () => {
  const dts = readFileSync(new URL("../node_modules/@raycast/api/types/index.d.ts", import.meta.url), "utf8");
  for (const icon of COMMAND_ICONS) assert.match(dts, new RegExp(`\\n\\s+${icon} = "`), icon);
});

test("validation errors are precise", () => {
  assert.match(parseCommandsConfig("{").ok ? "" : "x", /x/);
  const invalid = parseCommandsConfig("{ nope");
  assert.ok(!invalid.ok && invalid.errors[0].startsWith("Invalid JSON"));
  assert.deepEqual(errorsOf([]), ['The top level must be a JSON object with a "commands" array']);
  assert.ok(errorsOf({}).some((e) => e.startsWith("commands:")));
  const cases: [unknown, RegExp][] = [
    [{ ...base, argv: "echo hi" }, /commands\[0\]\.argv: must be a non-empty array/],
    [{ ...base, argv: ["echo", 1] }, /argv\[1\]: must be a string/],
    [{ ...base, mode: "popup" }, /mode: must be "output" or "terminal"/],
    [{ ...base, icon: "Nope" }, /icon: must be one of/],
    [{ ...base, id: "bad id" }, /id: may contain only/],
    [{ ...base, argv: ["echo", "{missing}"] }, /unknown token \{missing\}/],
    [{ ...base, cwd: "{nope}/x" }, /cwd: unknown token/],
    [{ ...base, env: { "1X": "y" } }, /not a valid variable name/],
    [{ ...base, env: { X: 1 } }, /env\.X: must be a string/],
    [{ ...base, confirm: 3 }, /confirm: must be a boolean or a non-empty message/],
    [{ ...base, destructive: "yes" }, /destructive: must be a boolean/],
    [{ ...base, arguments: [{ name: "home", title: "H", type: "text" }] }, /built-in token/],
    [{ ...base, arguments: [{ name: "x", title: "X", type: "number" }] }, /type: must be "text" or "dropdown"/],
    [{ ...base, arguments: [{ name: "x", title: "X", type: "dropdown" }] }, /needs "options" or "optionsArgv"/],
    [{ ...base, arguments: [{ name: "x", title: "X", type: "text", options: ["a"] }] }, /only a dropdown/],
    [
      {
        ...base,
        arguments: [
          { name: "x", title: "X", type: "text" },
          { name: "x", title: "Y", type: "text" },
        ],
      },
      /duplicate argument "x"/,
    ],
    [
      { ...base, arguments: [{ name: "x", title: "X", type: "dropdown", optionsArgv: ["ls", "{x}"] }] },
      /only built-in tokens/,
    ],
    [{ ...base, arguments: [{ name: "x", title: "X", type: "text", surprise: 1 }] }, /unknown key "surprise"/],
  ];
  for (const [command, pattern] of cases) {
    const errors = errorsOf({ commands: [command] });
    assert.ok(
      errors.some((e) => pattern.test(e)),
      `${JSON.stringify(command)} -> ${errors.join(" | ")}`,
    );
  }
  assert.ok(errorsOf({ commands: [base, base] }).some((e) => /duplicate id "a"/.test(e)));
});

test("overrides must reference existing commands", () => {
  const config = parseOk(JSON.stringify({ commands: [base], overrides: { apply: "a" } }));
  assert.equal(config.overrides.apply, "a");
  assert.ok(errorsOf({ commands: [base], overrides: { apply: "zzz" } })[0].includes('no command with id "zzz"'));
  assert.ok(errorsOf({ commands: [base], overrides: { sync: "a" } })[0].includes('unknown key "sync"'));
});

test("tokens: whole elements, substrings, escapes", () => {
  assert.deepEqual(tokensIn("a {b} \\{c} {d}e {1x} {}"), ["b", "d"]);
  const ctx = { home: "/h", workingTree: "/h/repo", sourceDir: "/h/repo/home", values: { b: "B", c: "C" } };
  assert.equal(substitute("{home}/x/{b}-{b}", ctx), "/h/x/B-B");
  assert.equal(substitute("\\{b} {b}", ctx), "{b} B");
  assert.equal(substitute('{"json": {}}', ctx), '{"json": {}}');
  assert.throws(() => substitute("{workingTree}", { home: "/h", values: {} }), /not available/);
  assert.throws(() => substitute("{zzz}", ctx), /No value for \{zzz\}/);
});

test("builds an invocation with {home}, ~/ expansion and builtin tokens", () => {
  const command: CustomCommand = {
    id: "x",
    title: "X",
    argv: ["{home}/.local/bin/tool", "~/notes", "~", "~user", "--dir={workingTree}/sub", "{name}"],
    cwd: "{workingTree}",
    env: { A: "{sourceDir}", B: "~/b", C: "{name}" },
    mode: "output",
    destructive: false,
    arguments: [{ name: "name", title: "Name", type: "text", optional: false }],
  };
  const inv = buildInvocation(command, {
    home: "/Users/alice",
    workingTree: "/Users/alice/repo",
    sourceDir: "/Users/alice/repo/home",
    values: { name: "$(touch pwned); ~/x" },
  });
  assert.deepEqual(inv.argv, [
    "/Users/alice/.local/bin/tool",
    "/Users/alice/notes",
    "/Users/alice",
    "~user",
    "--dir=/Users/alice/repo/sub",
    // The value reaches the program verbatim: no shell, no tilde expansion of user input.
    "$(touch pwned); ~/x",
  ]);
  assert.equal(inv.cwd, "/Users/alice/repo");
  assert.deepEqual(inv.env, { A: "/Users/alice/repo/home", B: "/Users/alice/b", C: "$(touch pwned); ~/x" });
});

test("an empty optional argument that is a whole argv element is dropped", () => {
  const config = parseOk(real);
  const converge = config.commands.find((c) => c.id === "converge")!;
  const ctx = {
    home: "/Users/alice",
    workingTree: "/Users/alice/Projects/dotfiles",
    values: {} as Record<string, string>,
  };
  assert.deepEqual(buildInvocation(converge, { ...ctx, values: { scripts: "" } }).argv, [
    "/Users/alice/Projects/dotfiles/bin/converge",
  ]);
  assert.deepEqual(buildInvocation(converge, { ...ctx, values: {} }).argv, [
    "/Users/alice/Projects/dotfiles/bin/converge",
  ]);
  assert.deepEqual(buildInvocation(converge, { ...ctx, values: { scripts: "uv-tools" } }).argv, [
    "/Users/alice/Projects/dotfiles/bin/converge",
    "uv-tools",
  ]);
  // A substring token with an empty value stays an (empty) substring: only whole-element tokens are dropped.
  const partial: CustomCommand = { ...converge, argv: ["tool", "--x={scripts}"] };
  assert.deepEqual(buildInvocation(partial, { ...ctx, values: { scripts: "" } }).argv, ["tool", "--x="]);
  // {home} in the real config's last command.
  const setup = config.commands.find((c) => c.id === "raycast-setup")!;
  assert.deepEqual(buildInvocation(setup, ctx).argv, ["/Users/alice/.local/bin/raycast-setup", "status"]);
  assert.equal(buildInvocation(setup, ctx).cwd, undefined);
});

test("an empty program name after substitution is an error", () => {
  const command: CustomCommand = {
    id: "x",
    title: "X",
    argv: ["{prog}", "a"],
    mode: "output",
    destructive: false,
    arguments: [{ name: "prog", title: "P", type: "text", optional: true }],
  };
  assert.throws(() => buildInvocation(command, { home: "/h", values: { prog: "" } }), /empty after substitution/);
});

test("argument value validation", () => {
  const config = parseOk(real);
  const check = config.commands.find((c) => c.id === "check")!;
  assert.deepEqual(validateValues(check, {}), ["Worktree is required"]);
  assert.deepEqual(validateValues(check, { worktree: "/a" }, { worktree: ["/a", "/b"] }), []);
  assert.match(validateValues(check, { worktree: "/c" }, { worktree: ["/a"] })[0], /not one of the options/);
  const converge = config.commands.find((c) => c.id === "converge")!;
  assert.deepEqual(validateValues(converge, {}), []);
  assert.match(validateValues(check, { worktree: "a\0b" })[0], /invalid character/);
});

test("option lines", () => {
  assert.deepEqual(parseOptionLines("a\n\n b \na\nc\tThe C\n"), [
    { value: "a", title: "a" },
    { value: " b ", title: "b" },
    { value: "c", title: "The C" },
  ]);
  assert.equal(parseOptionLines(Array.from({ length: 900 }, (_, i) => `v${i}`).join("\n")).length, 500);
});

test("confirmation messages", () => {
  const config = parseOk(real);
  const get = (id: string) => config.commands.find((c) => c.id === id)!;
  assert.match(confirmMessage(get("land")) ?? "", /Land this branch/);
  assert.equal(confirmMessage(get("test")), undefined);
  assert.equal(confirmMessage({ ...get("test"), destructive: true }), 'Run "Run Tests"?');
  assert.equal(confirmMessage({ ...get("test"), confirm: true }), 'Run "Run Tests"?');
});
