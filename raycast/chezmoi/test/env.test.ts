import assert from "node:assert/strict";
import { test } from "node:test";
import { BinaryNotFoundError, augmentedPath, childEnv, expandHome, resolveBinary, searchDirs } from "../src/lib/env.ts";

const home = "/Users/alice";

test("augmented PATH puts our directories first, keeps the inherited one and adds system dirs once", () => {
  const path = augmentedPath(home, "/usr/bin:/custom/bin");
  const parts = path.split(":");
  assert.deepEqual(parts.slice(0, 6), searchDirs(home));
  assert.ok(parts.includes("/custom/bin"));
  assert.equal(new Set(parts).size, parts.length);
  for (const dir of ["/usr/bin", "/bin", "/usr/sbin", "/sbin"]) assert.ok(parts.includes(dir));
  assert.ok(augmentedPath(home, undefined).endsWith("/usr/bin:/bin:/usr/sbin:/sbin"));
});

test("child env copies the base env and sets PATH", () => {
  const env = childEnv(home, { PATH: "/x", FOO: "1", UNDEF: undefined });
  assert.equal(env.FOO, "1");
  assert.ok(env.PATH.startsWith("/opt/homebrew/bin:"));
  assert.equal("UNDEF" in env, false);
  assert.equal(env.HOME, home);
});

test("expands ~", () => {
  assert.equal(expandHome("~", home), home);
  assert.equal(expandHome("~/x", home), "/Users/alice/x");
  assert.equal(expandHome("~x/y", home), "~x/y");
  assert.equal(expandHome("/abs", home), "/abs");
});

test("binary resolution order", async () => {
  const exists = new Set<string>();
  const lookups: string[] = [];
  const deps = {
    isExecutable: (p: string) => exists.has(p),
    loginShellLookup: async (name: string) => {
      lookups.push(name);
      return exists.has("/weird/bin/chezmoi") ? "/weird/bin/chezmoi" : undefined;
    },
  };
  await assert.rejects(() => resolveBinary("chezmoi", { home, deps }), BinaryNotFoundError);
  assert.deepEqual(lookups, ["chezmoi"]);

  exists.add("/weird/bin/chezmoi");
  assert.equal(await resolveBinary("chezmoi", { home, deps }), "/weird/bin/chezmoi");

  exists.add("/Users/alice/.local/bin/chezmoi");
  assert.equal(await resolveBinary("chezmoi", { home, deps }), "/Users/alice/.local/bin/chezmoi");

  exists.add("/opt/homebrew/bin/chezmoi");
  assert.equal(await resolveBinary("chezmoi", { home, deps }), "/opt/homebrew/bin/chezmoi");

  exists.add("/Users/alice/custom/chezmoi");
  assert.equal(
    await resolveBinary("chezmoi", { home, deps, preference: "~/custom/chezmoi" }),
    "/Users/alice/custom/chezmoi",
  );
  // A wrong preference is an error, not a silent fallback.
  await assert.rejects(() => resolveBinary("chezmoi", { home, deps, preference: "/nope/chezmoi" }), /preferences/);
  // Blank preference means search.
  assert.equal(await resolveBinary("chezmoi", { home, deps, preference: "  " }), "/opt/homebrew/bin/chezmoi");
});
