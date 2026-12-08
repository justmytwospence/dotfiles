/**
 * chezmoi client. Every call goes through `assertAllowedArgs`, which keeps the extension read-only except for the
 * two explicit, non-forced operations (`apply`, `update`) that always run with --no-tty and chezmoi's own hooks.
 */
import { statSync } from "node:fs";
import { runCapture, spawnStreaming } from "./exec.ts";
import type { RunResult, StreamHandle } from "./exec.ts";
import { LAST_COMMIT_FORMAT, parseGitStatus, parseLastCommit } from "./git.ts";
import type { GitState, LastCommit } from "./git.ts";
import { parseStatus } from "./status.ts";
import type { StatusEntry } from "./status.ts";
import { parseManaged } from "./managed.ts";
import type { ManagedEntry } from "./managed.ts";
import { parseDoctor } from "./doctor.ts";
import type { DoctorRow } from "./doctor.ts";

export class ChezmoiError extends Error {
  exitCode: number | null;
  output: string;
  constructor(message: string, exitCode: number | null, output: string) {
    super(message);
    this.name = "ChezmoiError";
    this.exitCode = exitCode;
    this.output = output;
  }
}

const ALLOWED_COMMANDS = new Set([
  "--version",
  "status",
  "managed",
  "diff",
  "verify",
  "doctor",
  "source-path",
  "data",
  "git",
  "apply",
  "update",
]);
const ALLOWED_GIT = new Set(["status", "log"]);
const FORBIDDEN_FLAGS = new Set(["--force", "--interactive"]);

/** Throws if `args` is not one of the operations this extension is allowed to run. */
export function assertAllowedArgs(args: string[]): void {
  const command = args[0];
  if (!command || !ALLOWED_COMMANDS.has(command)) throw new Error(`chezmoi ${command ?? ""} is not allowed here`);
  for (const arg of args) {
    if (arg === "--") break;
    if (FORBIDDEN_FLAGS.has(arg) || arg.startsWith("--force=")) throw new Error(`${arg} is never passed to chezmoi`);
  }
  if (command === "git") {
    if (args[1] !== "--" || !ALLOWED_GIT.has(args[2] ?? ""))
      throw new Error("Only read-only git status and log are allowed");
  }
  if ((command === "apply" || command === "update") && !args.includes("--no-tty")) {
    throw new Error(`chezmoi ${command} must run with --no-tty`);
  }
}

export function excludeArgs(types: string[]): string[] {
  return types.length > 0 ? [`--exclude=${types.join(",")}`] : [];
}

export function buildApplyArgs(options: { excludeScripts: boolean; target?: string }): string[] {
  const args = ["apply", "--no-tty"];
  if (options.excludeScripts) args.push("--exclude=scripts");
  if (options.target) args.push("--", options.target);
  return args;
}

export function buildUpdateArgs(options: { excludeScripts: boolean }): string[] {
  const args = ["update", "--no-tty"];
  if (options.excludeScripts) args.push("--exclude=scripts");
  return args;
}

export function buildDiffArgs(target: string, excludeTypes: string[]): string[] {
  return ["diff", "--no-pager", "--color=false", "--use-builtin-diff", ...excludeArgs(excludeTypes), "--", target];
}

export interface VersionInfo {
  version: string;
  commit?: string;
  date?: string;
}

export function parseVersion(stdout: string): VersionInfo | undefined {
  const match = /chezmoi version (\S+?)(?:,|\s|$)/.exec(stdout);
  if (!match) return undefined;
  return {
    version: match[1],
    commit: /commit (\w+)/.exec(stdout)?.[1],
    date: /built at ([^,\n]+)/.exec(stdout)?.[1],
  };
}

/** The only values read from `chezmoi data`: never the whole blob, which may contain secrets. */
export interface ChezmoiInfo {
  hostname?: string;
  os?: string;
  arch?: string;
  sourceDir?: string;
  workingTree?: string;
  configFile?: string;
}

export function parseInfo(json: string): ChezmoiInfo {
  let data: unknown;
  try {
    data = JSON.parse(json);
  } catch {
    throw new ChezmoiError("chezmoi data did not return valid JSON", null, "");
  }
  const chezmoi = (data as { chezmoi?: Record<string, unknown> } | null)?.chezmoi ?? {};
  const pick = (key: string) => (typeof chezmoi[key] === "string" ? (chezmoi[key] as string) : undefined);
  return {
    hostname: pick("hostname"),
    os: pick("os"),
    arch: pick("arch"),
    sourceDir: pick("sourceDir"),
    workingTree: pick("workingTree"),
    configFile: pick("configFile"),
  };
}

export interface WorkingTreeInfo {
  state: GitState;
  lastCommit?: LastCommit;
}

export interface ClientOptions {
  /** Absolute path of the chezmoi binary. */
  bin: string;
  env: Record<string, string>;
  home: string;
}

export interface VerifyResult {
  ok: boolean;
  exitCode: number | null;
  output: string;
}

export interface Client {
  options: ClientOptions;
  version(signal?: AbortSignal): Promise<VersionInfo | undefined>;
  info(signal?: AbortSignal): Promise<ChezmoiInfo>;
  sourcePath(target: string, signal?: AbortSignal): Promise<string>;
  status(excludeTypes: string[], signal?: AbortSignal): Promise<StatusEntry[]>;
  managed(signal?: AbortSignal): Promise<ManagedEntry[]>;
  doctor(signal?: AbortSignal): Promise<{ rows: DoctorRow[]; raw: string; exitCode: number | null }>;
  verify(excludeTypes: string[], signal?: AbortSignal): Promise<VerifyResult>;
  diff(target: string, excludeTypes: string[], signal?: AbortSignal): Promise<string>;
  workingTree(signal?: AbortSignal): Promise<WorkingTreeInfo | undefined>;
  /** Start a streaming `apply` or `update`. */
  stream(args: string[], onData: (chunk: string, stream: "stdout" | "stderr") => void, cwd?: string): StreamHandle;
}

function isDirectory(path: string): boolean {
  try {
    return statSync(path).isDirectory();
  } catch {
    return false;
  }
}

export function createClient(options: ClientOptions): Client {
  const run = async (args: string[], signal?: AbortSignal, timeoutMs = 120_000): Promise<RunResult> => {
    assertAllowedArgs(args);
    // --no-tty keeps chezmoi from prompting; `git` passes its arguments through, `--version` takes no flags.
    const addNoTty = args[0] !== "git" && args[0] !== "--version" && !args.includes("--no-tty");
    const fullArgs = addNoTty ? [args[0], "--no-tty", ...args.slice(1)] : args;
    const result = await runCapture(options.bin, fullArgs, { env: options.env, signal, timeoutMs });
    if (result.spawnError) throw new ChezmoiError(`Could not run chezmoi: ${result.spawnError}`, null, "");
    if (result.timedOut) throw new ChezmoiError(`chezmoi ${args[0]} timed out`, null, result.stderr);
    return result;
  };

  const ok = async (args: string[], signal?: AbortSignal): Promise<string> => {
    const result = await run(args, signal);
    if (result.code !== 0) {
      const output = (result.stderr || result.stdout).trim();
      throw new ChezmoiError(output.split("\n").pop() || `chezmoi ${args[0]} failed`, result.code, output);
    }
    return result.stdout;
  };

  return {
    options,
    async version(signal) {
      return parseVersion(await ok(["--version"], signal));
    },
    async info(signal) {
      return parseInfo(await ok(["data", "--format=json"], signal));
    },
    async sourcePath(target, signal) {
      return (await ok(["source-path", "--", target], signal)).trim();
    },
    async status(excludeTypes, signal) {
      return parseStatus(await ok(["status", "--path-style=absolute", ...excludeArgs(excludeTypes)], signal));
    },
    async managed(signal) {
      return parseManaged(await ok(["managed", "--format=json", "--path-style=all"], signal), isDirectory);
    },
    async doctor(signal) {
      const result = await run(["doctor"], signal, 60_000);
      const rows = parseDoctor(result.stdout);
      if (rows.length === 0) {
        const output = (result.stderr || result.stdout).trim();
        throw new ChezmoiError(output.split("\n").pop() || "chezmoi doctor produced no output", result.code, output);
      }
      return { rows, raw: result.stdout, exitCode: result.code };
    },
    async verify(excludeTypes, signal) {
      const result = await run(["verify", ...excludeArgs(excludeTypes)], signal);
      return { ok: result.code === 0, exitCode: result.code, output: (result.stderr + result.stdout).trim() };
    },
    async diff(target, excludeTypes, signal) {
      return ok(buildDiffArgs(target, excludeTypes), signal);
    },
    async workingTree(signal) {
      const statusResult = await run(["git", "--", "status", "--porcelain=v2", "--branch"], signal, 30_000);
      if (statusResult.code !== 0) return undefined;
      const state = parseGitStatus(statusResult.stdout);
      const logResult = await run(["git", "--", "log", "-1", LAST_COMMIT_FORMAT], signal, 30_000);
      return { state, lastCommit: logResult.code === 0 ? parseLastCommit(logResult.stdout) : undefined };
    },
    stream(args, onData, cwd) {
      assertAllowedArgs(args);
      return spawnStreaming(options.bin, args, { env: options.env, cwd }, onData);
    },
  };
}
