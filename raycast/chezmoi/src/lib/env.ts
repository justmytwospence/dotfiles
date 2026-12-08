import { execFile } from "node:child_process";
import { accessSync, constants, statSync } from "node:fs";
import { join } from "node:path";

/** Directories searched for binaries, and prepended to the PATH of every child process. */
export function searchDirs(home: string): string[] {
  return [
    "/opt/homebrew/bin",
    "/opt/homebrew/sbin",
    "/usr/local/bin",
    join(home, ".local/bin"),
    join(home, "bin"),
    join(home, "go/bin"),
  ];
}

export const SYSTEM_DIRS = ["/usr/bin", "/bin", "/usr/sbin", "/sbin"];

/** PATH for child processes: our directories, then the inherited PATH, then the system directories. */
export function augmentedPath(home: string, existing?: string): string {
  const seen = new Set<string>();
  const out: string[] = [];
  const inherited = (existing ?? "").split(":");
  for (const dir of [...searchDirs(home), ...inherited, ...SYSTEM_DIRS]) {
    if (dir && !seen.has(dir)) {
      seen.add(dir);
      out.push(dir);
    }
  }
  return out.join(":");
}

/** Environment for child processes, with the augmented PATH. Never adds variables that bypass hooks. */
export function childEnv(home: string, base: NodeJS.ProcessEnv = process.env): Record<string, string> {
  const env: Record<string, string> = {};
  for (const [key, value] of Object.entries(base)) {
    if (typeof value === "string") env[key] = value;
  }
  env.PATH = augmentedPath(home, base.PATH);
  env.HOME = env.HOME || home;
  return env;
}

export function expandHome(path: string, home: string): string {
  if (path === "~") return home;
  if (path.startsWith("~/")) return join(home, path.slice(2));
  return path;
}

export class BinaryNotFoundError extends Error {
  constructor(message: string) {
    super(message);
    this.name = "BinaryNotFoundError";
  }
}

export interface ResolveDeps {
  isExecutable(path: string): boolean;
  /** Ask the user's login shell where `name` lives (`command -v`). */
  loginShellLookup(name: string): Promise<string | undefined>;
}

export interface ResolveOptions {
  /** Value of the binary-path preference, if any. */
  preference?: string;
  home: string;
  deps: ResolveDeps;
}

/**
 * Find a binary: the preference if set (an invalid preference is an error, never silently ignored),
 * then the known directories, then the login shell.
 */
export async function resolveBinary(name: string, options: ResolveOptions): Promise<string> {
  const { preference, home, deps } = options;
  const trimmed = preference?.trim();
  if (trimmed) {
    const path = expandHome(trimmed, home);
    if (deps.isExecutable(path)) return path;
    throw new BinaryNotFoundError(`The ${name} path in the extension preferences is not an executable file: ${path}`);
  }
  for (const dir of searchDirs(home)) {
    const candidate = join(dir, name);
    if (deps.isExecutable(candidate)) return candidate;
  }
  const fromShell = await deps.loginShellLookup(name);
  if (fromShell && deps.isExecutable(fromShell)) return fromShell;
  throw new BinaryNotFoundError(
    `Could not find ${name}. Install it (for example with Homebrew) or set its path in the extension preferences.`,
  );
}

export function nodeResolveDeps(shell: string = process.env.SHELL || "/bin/zsh"): ResolveDeps {
  return {
    isExecutable(path) {
      try {
        if (!statSync(path).isFile()) return false;
        accessSync(path, constants.X_OK);
        return true;
      } catch {
        return false;
      }
    },
    loginShellLookup(name) {
      return new Promise((resolve) => {
        if (!/^[A-Za-z0-9._+-]+$/.test(name)) return resolve(undefined);
        execFile(shell, ["-l", "-c", `command -v ${name}`], { timeout: 5000 }, (error, stdout) => {
          if (error) return resolve(undefined);
          const line = stdout
            .split("\n")
            .map((l) => l.trim())
            .filter(Boolean)
            .pop();
          resolve(line && line.startsWith("/") ? line : undefined);
        });
      });
    },
  };
}
