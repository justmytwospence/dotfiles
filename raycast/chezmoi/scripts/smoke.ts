/**
 * Read-only smoke test against the real chezmoi on this machine:
 *   node --disable-warning=MODULE_TYPELESS_PACKAGE_JSON scripts/smoke.ts
 * Runs status, managed, doctor, verify, source-path, git state and one scoped diff. Prints counts only, never
 * contents, and never runs apply, update, add, re-add, forget or init.
 */
import { homedir } from "node:os";
import { createClient } from "../src/lib/chezmoi.ts";
import { prepareDiff } from "../src/lib/diff.ts";
import { childEnv, nodeResolveDeps, resolveBinary } from "../src/lib/env.ts";
import { countByKind } from "../src/lib/managed.ts";
import { countApplicable, groupBySection } from "../src/lib/status.ts";
import { summarizeDoctor } from "../src/lib/doctor.ts";

const home = homedir();
// Start from a minimal PATH, like Raycast does, to prove binary resolution and the augmented PATH work.
const minimal = { PATH: "/usr/bin:/bin", HOME: home } as NodeJS.ProcessEnv;
let failures = 0;

async function step<T>(name: string, fn: () => Promise<T>, describe: (value: T) => string): Promise<T | undefined> {
  const started = Date.now();
  try {
    const value = await fn();
    console.log(`ok    ${name.padEnd(12)} ${describe(value)} (${Date.now() - started} ms)`);
    return value;
  } catch (error) {
    failures++;
    console.log(`FAIL  ${name.padEnd(12)} ${error instanceof Error ? error.message : String(error)}`);
    return undefined;
  }
}

const bin = await resolveBinary("chezmoi", { home, deps: nodeResolveDeps() });
console.log(`binary       ${bin}`);
const client = createClient({ bin, env: childEnv(home, minimal), home });

await step(
  "version",
  () => client.version(),
  (v) => v?.version ?? "unknown",
);
const info = await step(
  "info",
  () => client.info(),
  (i) =>
    `keys=${Object.keys(i)
      .filter((k) => i[k as keyof typeof i])
      .join(",")}`,
);
const status = await step(
  "status",
  () => client.status([]),
  (entries) =>
    `${entries.length} entries, ${countApplicable(entries)} applicable, sections=${groupBySection(entries)
      .map((g) => `${g.section}:${g.entries.length}`)
      .join(",")}`,
);
const managed = await step(
  "managed",
  () => client.managed(),
  (entries) => `${entries.length} entries ${JSON.stringify(countByKind(entries))}`,
);
await step(
  "doctor",
  () => client.doctor(),
  (d) => `${d.rows.length} checks ${JSON.stringify(summarizeDoctor(d.rows))} exit=${d.exitCode}`,
);
await step(
  "verify",
  () => client.verify(["scripts"]),
  (v) => `ok=${v.ok} exit=${v.exitCode} outputLines=${v.output ? v.output.split("\n").length : 0}`,
);
await step(
  "working tree",
  () => client.workingTree(),
  (t) =>
    t
      ? `branch=${t.state.branch} upstream=${t.state.upstream ?? "none"} +${t.state.ahead}/-${t.state.behind} dirty=${t.state.dirty} lastCommit=${Boolean(t.lastCommit)}`
      : "not a git tree",
);

const managedByPath = new Map((managed ?? []).map((entry) => [entry.target, entry]));
const target = managed?.find((entry) => entry.kind === "file" && !entry.attributes.encrypted)?.target;
if (target) {
  await step(
    "source-path",
    () => client.sourcePath(target),
    (path) => `resolved=${path.length > 0} matchesManaged=${path === managedByPath.get(target)?.source}`,
  );
}

// One scoped diff of a non-encrypted drifted target, if any; otherwise of any managed file. Line counts only.
const drifted = status?.find((entry) => !managedByPath.get(entry.path)?.attributes.encrypted);
const diffTarget = drifted?.path ?? target;
if (diffTarget) {
  const raw = await step(
    "diff",
    () => client.diff(diffTarget, ["encrypted"]),
    (text) => `${text.split("\n").filter(Boolean).length} lines for ${drifted ? "a drifted" : "an in-sync"} target`,
  );
  if (raw !== undefined) {
    const prepared = prepareDiff(raw, diffTarget, { home, redact: true, hiddenPatterns: [] });
    console.log(
      `ok    ${"prepare".padEnd(12)} kind=${prepared.kind}${prepared.kind === "diff" ? ` redactedLines=${prepared.redactedLines}` : ""}`,
    );
  }
}

console.log(failures === 0 ? "\nsmoke: all steps passed" : `\nsmoke: ${failures} step(s) failed`);
console.log(`info present: ${Boolean(info)}`);
process.exit(failures === 0 ? 0 : 1);
