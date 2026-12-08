import { matchesAnyPattern, parsePatternList } from "./glob.ts";
import { redactDiff } from "./redact.ts";

export const ENTRY_TYPES = [
  "all",
  "dirs",
  "files",
  "remove",
  "scripts",
  "symlinks",
  "always",
  "encrypted",
  "externals",
  "templates",
];

export interface TypeList {
  types: string[];
  invalid: string[];
}

/** Parse a comma-separated entry-type list; `mustInclude` entries are always present. */
export function parseTypeList(value: string | undefined, mustInclude: string[] = []): TypeList {
  const types: string[] = [];
  const invalid: string[] = [];
  for (const part of [...parsePatternList(value), ...mustInclude]) {
    const type = part.toLowerCase();
    if (!ENTRY_TYPES.includes(type)) {
      invalid.push(part);
    } else if (!types.includes(type)) {
      types.push(type);
    }
  }
  return { types, invalid };
}

export interface DiffSettings {
  home: string;
  redact: boolean;
  hiddenPatterns: string[];
  encrypted?: boolean;
}

export type PreparedDiff =
  | { kind: "hidden"; reason: string }
  | { kind: "empty" }
  | { kind: "diff"; text: string; redactedLines: number; truncated: boolean };

export const MAX_DIFF_CHARS = 200_000;

/** Decide what may be shown for a raw diff of `target`. */
export function prepareDiff(raw: string, target: string, settings: DiffSettings): PreparedDiff {
  if (settings.encrypted) return { kind: "hidden", reason: "This entry is encrypted; its contents are never shown." };
  if (matchesAnyPattern(target, settings.hiddenPatterns, settings.home)) {
    return { kind: "hidden", reason: "This target matches a hidden-target pattern in the extension preferences." };
  }
  if (raw.trim() === "") return { kind: "empty" };
  let text = raw;
  let truncated = false;
  if (text.length > MAX_DIFF_CHARS) {
    text = text.slice(0, MAX_DIFF_CHARS);
    truncated = true;
  }
  let redactedLines = 0;
  if (settings.redact) {
    const result = redactDiff(text);
    text = result.text;
    redactedLines = result.redactedLines;
  }
  return { kind: "diff", text, redactedLines, truncated };
}
