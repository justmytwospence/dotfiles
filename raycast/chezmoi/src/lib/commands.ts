/**
 * Custom commands: a strictly validated JSON schema and shell-free argument substitution.
 *
 * Nothing here runs a shell. Commands are argv arrays; `{name}` tokens are replaced inside argv elements only.
 */
import { expandHome } from "./env.ts";

export const COMMAND_ICONS = [
  "ArrowClockwise",
  "Bolt",
  "Box",
  "Bug",
  "Cd",
  "CheckCircle",
  "Checkmark",
  "Clock",
  "Cloud",
  "Code",
  "Cog",
  "Document",
  "Download",
  "Envelope",
  "Eye",
  "Folder",
  "Gear",
  "Globe",
  "Hammer",
  "Hourglass",
  "Info",
  "Key",
  "Layers",
  "Link",
  "List",
  "Lock",
  "Network",
  "Pencil",
  "Pin",
  "Play",
  "Plug",
  "Print",
  "Repeat",
  "Rocket",
  "Shield",
  "Stars",
  "Stop",
  "Switch",
  "Tag",
  "Terminal",
  "Trash",
  "Tray",
  "Upload",
  "Wand",
  "Wifi",
  "Window",
] as const;

export type CommandIcon = (typeof COMMAND_ICONS)[number];

/** Tokens every command can use without declaring them. */
export const BUILTIN_TOKENS = ["workingTree", "sourceDir", "home"] as const;

export interface CommandArgument {
  name: string;
  title: string;
  type: "text" | "dropdown";
  optional: boolean;
  placeholder?: string;
  options?: string[];
  optionsArgv?: string[];
}

export interface CustomCommand {
  id: string;
  title: string;
  subtitle?: string;
  icon?: CommandIcon;
  argv: string[];
  cwd?: string;
  env?: Record<string, string>;
  mode: "output" | "terminal";
  /** A message, or true for a generic one. */
  confirm?: string | boolean;
  destructive: boolean;
  arguments: CommandArgument[];
}

export interface CommandsConfig {
  commands: CustomCommand[];
  overrides: { apply?: string; update?: string };
}

export type ParseResult = { ok: true; config: CommandsConfig } | { ok: false; errors: string[] };

const TOKEN = /\\\{([A-Za-z_][A-Za-z0-9_]*)\}|\{([A-Za-z_][A-Za-z0-9_]*)\}/g;
const NAME = /^[A-Za-z_][A-Za-z0-9_]*$/;
const ID = /^[A-Za-z0-9][A-Za-z0-9_-]*$/;
const ENV_NAME = /^[A-Za-z_][A-Za-z0-9_]*$/;

/** Token names used by a template string (escaped `\{name}` is literal text, not a token). */
export function tokensIn(template: string): string[] {
  const names: string[] = [];
  for (const match of template.matchAll(TOKEN)) {
    if (match[2] !== undefined) names.push(match[2]);
  }
  return names;
}

type Obj = Record<string, unknown>;

function isObject(value: unknown): value is Obj {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

class Collector {
  errors: string[] = [];
  add(path: string, message: string) {
    this.errors.push(`${path}: ${message}`);
  }
}

function checkKeys(obj: Obj, allowed: string[], path: string, c: Collector, ignoreUnderscore = false) {
  for (const key of Object.keys(obj)) {
    if (allowed.includes(key)) continue;
    if (ignoreUnderscore && key.startsWith("_")) continue;
    c.add(path, `unknown key "${key}" (allowed: ${allowed.join(", ")})`);
  }
}

function stringField(obj: Obj, key: string, path: string, c: Collector, required: boolean): string | undefined {
  const value = obj[key];
  if (value === undefined) {
    if (required) c.add(`${path}.${key}`, "is required");
    return undefined;
  }
  if (typeof value !== "string" || value.trim() === "") {
    c.add(`${path}.${key}`, "must be a non-empty string");
    return undefined;
  }
  return value;
}

function argvField(value: unknown, path: string, c: Collector): string[] | undefined {
  if (!Array.isArray(value) || value.length === 0) {
    c.add(path, "must be a non-empty array of strings (no shell is used)");
    return undefined;
  }
  const out: string[] = [];
  let ok = true;
  value.forEach((item, index) => {
    if (typeof item !== "string") {
      c.add(`${path}[${index}]`, "must be a string");
      ok = false;
    } else {
      out.push(item);
    }
  });
  if (ok && out[0] === "") {
    c.add(`${path}[0]`, "the program name must not be empty");
    ok = false;
  }
  return ok ? out : undefined;
}

function parseArgument(value: unknown, path: string, c: Collector): CommandArgument | undefined {
  if (!isObject(value)) {
    c.add(path, "must be an object");
    return undefined;
  }
  checkKeys(value, ["name", "title", "type", "optional", "placeholder", "options", "optionsArgv"], path, c);
  const name = stringField(value, "name", path, c, true);
  const title = stringField(value, "title", path, c, true);
  if (name && !NAME.test(name))
    c.add(`${path}.name`, "must start with a letter or underscore and contain only letters, digits and underscores");
  if (name && (BUILTIN_TOKENS as readonly string[]).includes(name)) {
    c.add(`${path}.name`, `"${name}" is a built-in token and cannot be used as an argument name`);
  }
  const type = value.type;
  if (type !== "text" && type !== "dropdown") c.add(`${path}.type`, 'must be "text" or "dropdown"');
  if (value.optional !== undefined && typeof value.optional !== "boolean")
    c.add(`${path}.optional`, "must be a boolean");
  if (value.placeholder !== undefined && typeof value.placeholder !== "string")
    c.add(`${path}.placeholder`, "must be a string");
  let options: string[] | undefined;
  if (value.options !== undefined) {
    if (!Array.isArray(value.options) || value.options.some((o) => typeof o !== "string" || o === "")) {
      c.add(`${path}.options`, "must be an array of non-empty strings");
    } else {
      options = value.options as string[];
    }
  }
  let optionsArgv: string[] | undefined;
  if (value.optionsArgv !== undefined) optionsArgv = argvField(value.optionsArgv, `${path}.optionsArgv`, c);
  if (
    type === "dropdown" &&
    !options &&
    !optionsArgv &&
    value.options === undefined &&
    value.optionsArgv === undefined
  ) {
    c.add(path, 'a dropdown needs "options" or "optionsArgv"');
  }
  if (type === "text" && (value.options !== undefined || value.optionsArgv !== undefined)) {
    c.add(path, 'only a dropdown can have "options" or "optionsArgv"');
  }
  if (!name || !title || (type !== "text" && type !== "dropdown")) return undefined;
  return {
    name,
    title,
    type,
    optional: value.optional === true,
    placeholder: typeof value.placeholder === "string" ? value.placeholder : undefined,
    options,
    optionsArgv,
  };
}

function parseCommand(value: unknown, index: number, c: Collector): CustomCommand | undefined {
  const path = `commands[${index}]`;
  if (!isObject(value)) {
    c.add(path, "must be an object");
    return undefined;
  }
  checkKeys(
    value,
    ["id", "title", "subtitle", "icon", "argv", "cwd", "env", "mode", "confirm", "destructive", "arguments"],
    path,
    c,
  );
  const id = stringField(value, "id", path, c, true);
  if (id && !ID.test(id)) c.add(`${path}.id`, "may contain only letters, digits, dashes and underscores");
  const title = stringField(value, "title", path, c, true);
  const subtitle = stringField(value, "subtitle", path, c, false);
  let icon: CommandIcon | undefined;
  if (value.icon !== undefined) {
    if (typeof value.icon === "string" && (COMMAND_ICONS as readonly string[]).includes(value.icon)) {
      icon = value.icon as CommandIcon;
    } else {
      c.add(`${path}.icon`, `must be one of: ${COMMAND_ICONS.join(", ")}`);
    }
  }
  const argv =
    value.argv === undefined
      ? (c.add(`${path}.argv`, "is required"), undefined)
      : argvField(value.argv, `${path}.argv`, c);
  const cwd = stringField(value, "cwd", path, c, false);

  let env: Record<string, string> | undefined;
  if (value.env !== undefined) {
    if (!isObject(value.env)) {
      c.add(`${path}.env`, "must be an object of strings");
    } else {
      env = {};
      for (const [key, v] of Object.entries(value.env)) {
        if (!ENV_NAME.test(key)) c.add(`${path}.env.${key}`, "is not a valid variable name");
        else if (typeof v !== "string") c.add(`${path}.env.${key}`, "must be a string");
        else env[key] = v;
      }
    }
  }

  const mode = value.mode;
  if (mode !== "output" && mode !== "terminal") c.add(`${path}.mode`, 'must be "output" or "terminal"');

  let confirm: string | boolean | undefined;
  if (value.confirm !== undefined) {
    if (typeof value.confirm === "boolean" || (typeof value.confirm === "string" && value.confirm.trim() !== "")) {
      confirm = value.confirm;
    } else {
      c.add(`${path}.confirm`, "must be a boolean or a non-empty message");
    }
  }
  if (value.destructive !== undefined && typeof value.destructive !== "boolean") {
    c.add(`${path}.destructive`, "must be a boolean");
  }

  const args: CommandArgument[] = [];
  if (value.arguments !== undefined) {
    if (!Array.isArray(value.arguments)) {
      c.add(`${path}.arguments`, "must be an array");
    } else {
      value.arguments.forEach((item, i) => {
        const parsed = parseArgument(item, `${path}.arguments[${i}]`, c);
        if (!parsed) return;
        if (args.some((a) => a.name === parsed.name))
          c.add(`${path}.arguments[${i}].name`, `duplicate argument "${parsed.name}"`);
        args.push(parsed);
      });
    }
  }

  // Every token must be an argument or a built-in.
  const known = new Set<string>([...BUILTIN_TOKENS, ...args.map((a) => a.name)]);
  const checkTokens = (template: string, where: string) => {
    for (const token of tokensIn(template)) {
      if (!known.has(token)) {
        c.add(
          where,
          `unknown token {${token}} (declare it in "arguments" or use ${BUILTIN_TOKENS.map((t) => `{${t}}`).join(", ")})`,
        );
      }
    }
  };
  argv?.forEach((item, i) => checkTokens(item, `${path}.argv[${i}]`));
  if (cwd) checkTokens(cwd, `${path}.cwd`);
  if (env) for (const [key, v] of Object.entries(env)) checkTokens(v, `${path}.env.${key}`);
  args.forEach((arg, ai) => {
    arg.optionsArgv?.forEach((item, i) => {
      for (const token of tokensIn(item)) {
        if (!(BUILTIN_TOKENS as readonly string[]).includes(token)) {
          c.add(`${path}.arguments[${ai}].optionsArgv[${i}]`, `only built-in tokens can be used here, not {${token}}`);
        }
      }
    });
  });

  if (!id || !title || !argv || (mode !== "output" && mode !== "terminal")) return undefined;
  return {
    id,
    title,
    subtitle,
    icon,
    argv,
    cwd,
    env,
    mode,
    confirm,
    destructive: value.destructive === true,
    arguments: args,
  };
}

export function parseCommandsConfig(text: string): ParseResult {
  let data: unknown;
  try {
    data = JSON.parse(text);
  } catch (error) {
    return { ok: false, errors: [`Invalid JSON: ${error instanceof Error ? error.message : String(error)}`] };
  }
  const c = new Collector();
  if (!isObject(data)) return { ok: false, errors: ['The top level must be a JSON object with a "commands" array'] };
  // Keys starting with "_" (such as "_comment") and "$schema" are ignored at the top level.
  checkKeys(data, ["commands", "overrides", "$schema"], "config", c, true);

  const commands: CustomCommand[] = [];
  if (!Array.isArray(data.commands)) {
    c.add("commands", "is required and must be an array");
  } else {
    data.commands.forEach((item, index) => {
      const command = parseCommand(item, index, c);
      if (!command) return;
      if (commands.some((other) => other.id === command.id))
        c.add(`commands[${index}].id`, `duplicate id "${command.id}"`);
      commands.push(command);
    });
  }

  const overrides: CommandsConfig["overrides"] = {};
  if (data.overrides !== undefined) {
    if (!isObject(data.overrides)) {
      c.add("overrides", "must be an object");
    } else {
      checkKeys(data.overrides, ["apply", "update"], "overrides", c);
      for (const key of ["apply", "update"] as const) {
        const value = data.overrides[key];
        if (value === undefined) continue;
        if (typeof value !== "string") c.add(`overrides.${key}`, "must be a command id");
        else if (!commands.some((command) => command.id === value))
          c.add(`overrides.${key}`, `no command with id "${value}"`);
        else overrides[key] = value;
      }
    }
  }

  if (c.errors.length > 0) return { ok: false, errors: c.errors };
  return { ok: true, config: { commands, overrides } };
}

export interface SubstitutionContext {
  home: string;
  workingTree?: string;
  sourceDir?: string;
  /** Argument values by name. */
  values: Record<string, string>;
}

export class SubstitutionError extends Error {
  constructor(message: string) {
    super(message);
    this.name = "SubstitutionError";
  }
}

function tokenValue(name: string, ctx: SubstitutionContext): string {
  switch (name) {
    case "home":
      return ctx.home;
    case "workingTree":
    case "sourceDir": {
      const value = ctx[name];
      if (!value) {
        throw new SubstitutionError(
          `{${name}} is not available: chezmoi did not report a ${name === "workingTree" ? "working tree" : "source directory"}.`,
        );
      }
      return value;
    }
    default:
      if (name in ctx.values) return ctx.values[name];
      throw new SubstitutionError(`No value for {${name}}`);
  }
}

/** Replace tokens in one string. `\{name}` stays literal. Never evaluated by a shell. */
export function substitute(template: string, ctx: SubstitutionContext): string {
  return template.replace(TOKEN, (_whole, escaped: string | undefined, name: string | undefined) =>
    escaped !== undefined ? `{${escaped}}` : tokenValue(name as string, ctx),
  );
}

/** Expand a leading `~` or `~/` in a template (before substitution, so values are never rewritten). */
function expandTemplate(template: string, ctx: SubstitutionContext): string {
  return substitute(expandHome(template, ctx.home), ctx);
}

function isWholeToken(element: string, args: CommandArgument[]): CommandArgument | undefined {
  const match = /^\{([A-Za-z_][A-Za-z0-9_]*)\}$/.exec(element);
  return match ? args.find((arg) => arg.name === match[1]) : undefined;
}

/**
 * Build argv: leading `~/` expanded, tokens substituted, and an element that is exactly one argument token is
 * dropped when that (optional) argument is empty.
 */
export function buildArgv(argv: string[], args: CommandArgument[], ctx: SubstitutionContext): string[] {
  const out: string[] = [];
  for (const [index, element] of argv.entries()) {
    // The program (argv[0]) is never dropped: an empty one is an error below.
    const arg = index > 0 ? isWholeToken(element, args) : undefined;
    if (arg && (ctx.values[arg.name] ?? "") === "") continue;
    out.push(expandTemplate(element, ctx));
  }
  if (out.length === 0 || out[0] === "") throw new SubstitutionError("The command line is empty after substitution");
  return out;
}

export function buildCwd(cwd: string | undefined, ctx: SubstitutionContext): string | undefined {
  return cwd === undefined ? undefined : expandTemplate(cwd, ctx);
}

export function buildEnv(env: Record<string, string> | undefined, ctx: SubstitutionContext): Record<string, string> {
  const out: Record<string, string> = {};
  for (const [key, value] of Object.entries(env ?? {})) out[key] = expandTemplate(value, ctx);
  return out;
}

export interface Invocation {
  argv: string[];
  cwd?: string;
  env: Record<string, string>;
}

export function buildInvocation(command: CustomCommand, ctx: SubstitutionContext): Invocation {
  return {
    argv: buildArgv(command.argv, command.arguments, ctx),
    cwd: buildCwd(command.cwd, ctx),
    env: buildEnv(command.env, ctx),
  };
}

/** Argument values that are missing or not allowed. Dynamic dropdown options are passed in `optionsByName`. */
export function validateValues(
  command: CustomCommand,
  values: Record<string, string>,
  optionsByName: Record<string, string[]> = {},
): string[] {
  const errors: string[] = [];
  for (const arg of command.arguments) {
    const value = values[arg.name] ?? "";
    if (value.includes("\0")) errors.push(`${arg.title} contains an invalid character`);
    if (value === "") {
      if (!arg.optional) errors.push(`${arg.title} is required`);
      continue;
    }
    const options = arg.options ?? optionsByName[arg.name];
    if (arg.type === "dropdown" && options && !options.includes(value))
      errors.push(`${arg.title}: "${value}" is not one of the options`);
  }
  return errors;
}

/** One dropdown option per non-empty line; `value<TAB>title` gives a separate title. */
export function parseOptionLines(stdout: string, limit = 500): { value: string; title: string }[] {
  const options: { value: string; title: string }[] = [];
  const seen = new Set<string>();
  for (const raw of stdout.split("\n")) {
    const line = raw.replace(/\r$/, "");
    if (line.trim() === "") continue;
    const [value, title] = line.includes("\t")
      ? [line.slice(0, line.indexOf("\t")), line.slice(line.indexOf("\t") + 1)]
      : [line, line];
    if (value === "" || seen.has(value)) continue;
    seen.add(value);
    options.push({ value, title: title.trim() || value });
    if (options.length >= limit) break;
  }
  return options;
}

export function confirmMessage(command: CustomCommand): string | undefined {
  if (typeof command.confirm === "string") return command.confirm;
  if (command.confirm === true || command.destructive) return `Run "${command.title}"?`;
  return undefined;
}

export const EXAMPLE_COMMANDS = `{
  "_comment": "Commands for the Chezmoi Raycast extension. Each command is an argv array: no shell is involved.",
  "commands": [
    {
      "id": "git-status",
      "title": "Git Status of the Working Tree",
      "subtitle": "Uncommitted changes in your dotfiles repository",
      "icon": "Code",
      "argv": ["chezmoi", "git", "--", "status", "--short", "--branch"],
      "mode": "output"
    },
    {
      "id": "git-log",
      "title": "Recent Commits",
      "icon": "Clock",
      "argv": ["chezmoi", "git", "--", "log", "--oneline", "-n", "{count}"],
      "mode": "output",
      "arguments": [
        { "name": "count", "title": "Number of Commits", "type": "text", "placeholder": "20" }
      ]
    },
    {
      "id": "show-commit",
      "title": "Show Commit",
      "icon": "Tag",
      "argv": ["chezmoi", "git", "--", "show", "--stat", "{commit}"],
      "mode": "output",
      "arguments": [
        {
          "name": "commit",
          "title": "Commit",
          "type": "dropdown",
          "optionsArgv": ["chezmoi", "git", "--", "log", "--format=%h%x09%s", "-n", "30"]
        }
      ]
    },
    {
      "id": "shell",
      "title": "Open a Shell in the Working Tree",
      "icon": "Terminal",
      "argv": ["/bin/zsh", "-l"],
      "cwd": "{workingTree}",
      "mode": "terminal"
    }
  ]
}
`;
