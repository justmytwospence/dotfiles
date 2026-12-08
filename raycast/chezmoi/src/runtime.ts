import { Clipboard, getPreferenceValues, open, showToast, Toast } from "@raycast/api";
import { showFailureToast } from "@raycast/utils";
import { mkdir, readFile, stat, writeFile } from "node:fs/promises";
import { homedir } from "node:os";
import { dirname } from "node:path";
import { createClient } from "./lib/chezmoi.ts";
import type { Client } from "./lib/chezmoi.ts";
import { parseCommandsConfig, EXAMPLE_COMMANDS } from "./lib/commands.ts";
import type { CommandsConfig } from "./lib/commands.ts";
import { parseTypeList } from "./lib/diff.ts";
import type { DiffSettings } from "./lib/diff.ts";
import { childEnv, expandHome, nodeResolveDeps, resolveBinary } from "./lib/env.ts";
import { runCapture } from "./lib/exec.ts";
import { parsePatternList } from "./lib/glob.ts";
import { planTerminalLaunch } from "./lib/terminal.ts";

export const HOME = homedir();
export const DEFAULT_COMMANDS_FILE = "~/.config/raycast-chezmoi/commands.json";

export function getPrefs(): Preferences {
  return getPreferenceValues<Preferences>();
}

let cached: { key: string; client: Client } | undefined;

/** The chezmoi client for the current preferences. Throws BinaryNotFoundError with an actionable message. */
export async function getClient(): Promise<Client> {
  const preference = getPrefs().chezmoiPath?.trim() ?? "";
  if (cached && cached.key === preference) return cached.client;
  const bin = await resolveBinary("chezmoi", { preference, home: HOME, deps: nodeResolveDeps() });
  const client = createClient({ bin, env: childEnv(HOME), home: HOME });
  cached = { key: preference, client };
  return client;
}

/** Entry types excluded from diffs: the preference, plus `encrypted` always. */
export function diffExcludeTypes(): string[] {
  return parseTypeList(getPrefs().diffExcludeTypes, ["encrypted"]).types;
}

export function diffSettings(encrypted?: boolean): DiffSettings {
  const prefs = getPrefs();
  return {
    home: HOME,
    redact: prefs.redactDiffs !== false,
    hiddenPatterns: parsePatternList(prefs.hiddenTargets),
    encrypted,
  };
}

export function applyExcludeScripts(): boolean {
  return getPrefs().excludeScriptsFromApply === true;
}

export function verifyExcludeTypes(): string[] {
  return getPrefs().excludeScriptsFromVerify === true ? ["scripts"] : [];
}

/** Status listings follow apply's script setting, so the preview matches what apply will do. */
export function statusExcludeTypes(): string[] {
  return applyExcludeScripts() ? ["scripts"] : [];
}

export function commandsFilePath(): string {
  return expandHome(getPrefs().customCommandsFile?.trim() || DEFAULT_COMMANDS_FILE, HOME);
}

export type CommandsFileState =
  | { state: "missing"; path: string }
  | { state: "invalid"; path: string; errors: string[] }
  | { state: "ok"; path: string; config: CommandsConfig };

export async function loadCommandsFile(): Promise<CommandsFileState> {
  const path = commandsFilePath();
  let text: string;
  try {
    text = await readFile(path, "utf8");
  } catch (error) {
    if ((error as NodeJS.ErrnoException).code === "ENOENT") return { state: "missing", path };
    return { state: "invalid", path, errors: [`Could not read ${path}: ${(error as Error).message}`] };
  }
  const result = parseCommandsConfig(text);
  return result.ok ? { state: "ok", path, config: result.config } : { state: "invalid", path, errors: result.errors };
}

/** Write the example commands file, never overwriting an existing one. */
export async function createExampleCommandsFile(): Promise<string> {
  const path = commandsFilePath();
  try {
    await stat(path);
    throw new Error(`${path} already exists`);
  } catch (error) {
    if ((error as NodeJS.ErrnoException).code !== "ENOENT") throw error;
  }
  await mkdir(dirname(path), { recursive: true });
  await writeFile(path, EXAMPLE_COMMANDS, { flag: "wx" });
  return path;
}

/** Open a file or directory in the configured editor, or the default application. */
export async function openInEditor(path: string): Promise<void> {
  const editor = getPrefs().editorApp;
  await (editor ? open(path, editor) : open(path));
}

/** Open the source file behind a target in the editor. Never opens the deployed target. */
export async function openSourceFile(client: Client, target: string, knownSource?: string): Promise<void> {
  const toast = await showToast({ style: Toast.Style.Animated, title: "Finding source file" });
  try {
    const source = knownSource ?? (await client.sourcePath(target));
    await openInEditor(source);
    await toast.hide();
  } catch (error) {
    toast.hide();
    await showFailureToast(error, { title: "Could not open the source file" });
  }
}

/** Open a directory in the configured terminal app. */
export async function openDirectoryInTerminal(path: string): Promise<void> {
  const terminal = getPrefs().terminalApp;
  await (terminal ? open(path, terminal) : open(path, "Terminal"));
}

/** Run argv in the user's terminal, or copy the command when the terminal cannot be scripted. */
export async function runInTerminal(
  argv: string[],
  cwd: string | undefined,
  env: Record<string, string>,
): Promise<void> {
  const plan = planTerminalLaunch({
    app: getPrefs().terminalApp,
    argv,
    cwd,
    env: { PATH: childEnv(HOME).PATH, ...env },
  });
  if (plan.kind === "clipboard") {
    await Clipboard.copy(plan.text);
    await showToast({ style: Toast.Style.Success, title: "Command copied", message: plan.reason });
    return;
  }
  const result = await runCapture(plan.file, plan.args, { env: childEnv(HOME), timeoutMs: 15_000 });
  if (result.code !== 0) {
    throw new Error((result.stderr || result.spawnError || `Could not open ${plan.terminal}`).trim());
  }
  await showToast({ style: Toast.Style.Success, title: `Opened in ${plan.terminal}` });
}

/** Resolve a custom command's program: `chezmoi` follows the preference, bare names are searched like chezmoi itself. */
export async function resolveProgram(program: string): Promise<string> {
  if (program === "chezmoi") {
    try {
      return (await getClient()).options.bin;
    } catch {
      return program;
    }
  }
  if (program.includes("/")) return program;
  try {
    return await resolveBinary(program, { home: HOME, deps: nodeResolveDeps() });
  } catch {
    return program;
  }
}

/** Values for the {workingTree} and {sourceDir} tokens, when chezmoi can report them. */
export async function commandTokens(): Promise<{ workingTree?: string; sourceDir?: string }> {
  try {
    const info = await (await getClient()).info();
    return { workingTree: info.workingTree, sourceDir: info.sourceDir };
  } catch {
    return {};
  }
}
