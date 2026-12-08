import { commandLine, shellQuote } from "./format.ts";

export interface TerminalApp {
  name?: string;
  path?: string;
  bundleId?: string;
}

export interface TerminalRequest {
  app?: TerminalApp;
  argv: string[];
  cwd?: string;
  env?: Record<string, string>;
}

export type LaunchPlan =
  | { kind: "exec"; file: string; args: string[]; terminal: string }
  | { kind: "clipboard"; text: string; reason: string };

export type TerminalKind = "ghostty" | "terminal" | "iterm" | "other";

export function terminalKind(app: TerminalApp | undefined): TerminalKind {
  const id = (app?.bundleId ?? "").toLowerCase();
  const name = (app?.name ?? "").toLowerCase();
  if (id === "com.mitchellh.ghostty" || name === "ghostty") return "ghostty";
  if (id === "com.apple.terminal" || name === "terminal") return "terminal";
  if (id === "com.googlecode.iterm2" || name === "iterm" || name === "iterm2") return "iterm";
  return "other";
}

function envPairs(env: Record<string, string> | undefined): string[] {
  return Object.entries(env ?? {}).map(([key, value]) => `${key}=${value}`);
}

/** `cd <cwd> && env K=V program args...`, fully quoted for a POSIX shell. */
export function shellCommandLine(request: Pick<TerminalRequest, "argv" | "cwd" | "env">): string {
  const pairs = envPairs(request.env);
  const run = commandLine(pairs.length > 0 ? ["env", ...pairs, ...request.argv] : request.argv);
  return request.cwd ? `cd ${shellQuote(request.cwd)} && ${run}` : run;
}

/** Plan how to run `argv` in the user's terminal. Ghostty receives argv directly (no shell), the others a quoted line. */
export function planTerminalLaunch(request: TerminalRequest): LaunchPlan {
  const kind = terminalKind(request.app);
  const line = shellCommandLine(request);
  switch (kind) {
    case "ghostty": {
      const pairs = envPairs(request.env);
      const program = pairs.length > 0 ? ["/usr/bin/env", ...pairs, ...request.argv] : request.argv;
      const args = ["-na", request.app?.path || "Ghostty", "--args"];
      if (request.cwd) args.push(`--working-directory=${request.cwd}`);
      // Keep the window open so the output stays readable; `-e` must come last because it takes the rest of argv.
      args.push("--wait-after-command=true", "-e", ...program);
      return { kind: "exec", file: "/usr/bin/open", args, terminal: "Ghostty" };
    }
    case "terminal":
      return {
        kind: "exec",
        file: "/usr/bin/osascript",
        args: [
          "-e",
          "on run argv",
          "-e",
          'tell application "Terminal"',
          "-e",
          "activate",
          "-e",
          "do script (item 1 of argv)",
          "-e",
          "end tell",
          "-e",
          "end run",
          line,
        ],
        terminal: "Terminal",
      };
    case "iterm":
      return {
        kind: "exec",
        file: "/usr/bin/osascript",
        args: [
          "-e",
          "on run argv",
          "-e",
          'tell application "iTerm"',
          "-e",
          "activate",
          "-e",
          "set newWindow to (create window with default profile)",
          "-e",
          "tell current session of newWindow to write text (item 1 of argv)",
          "-e",
          "end tell",
          "-e",
          "end run",
          line,
        ],
        terminal: "iTerm",
      };
    default:
      return {
        kind: "clipboard",
        text: line,
        reason: request.app?.name
          ? `${request.app.name} cannot be scripted, so the command was copied instead.`
          : "No supported terminal is configured, so the command was copied instead.",
      };
  }
}
