import { expandHome } from "./env.ts";

export function parsePatternList(value: string | undefined): string[] {
  return (value ?? "")
    .split(",")
    .map((part) => part.trim())
    .filter(Boolean);
}

function escapeRegex(char: string): string {
  return /[\\^$.*+?()[\]{}|/]/.test(char) ? `\\${char}` : char;
}

/** Translate a glob (`*`, `**`, `?`) to an anchored regular expression. */
export function globToRegExp(pattern: string): RegExp {
  let source = "";
  for (let i = 0; i < pattern.length; i++) {
    const char = pattern[i];
    if (char === "*") {
      if (pattern[i + 1] === "*") {
        i++;
        if (pattern[i + 1] === "/") {
          i++;
          source += "(?:.*/)?";
        } else {
          source += ".*";
        }
      } else {
        source += "[^/]*";
      }
    } else if (char === "?") {
      source += "[^/]";
    } else {
      source += escapeRegex(char);
    }
  }
  return new RegExp(`^${source}$`);
}

/**
 * Whether `target` (absolute path) matches any pattern. Patterns may start with `~`, be absolute, or be relative to
 * the home directory. A pattern without a slash matches the base name at any depth (`*.env`).
 */
export function matchesAnyPattern(target: string, patterns: string[], home: string): boolean {
  const relative = target.startsWith(`${home}/`) ? target.slice(home.length + 1) : target;
  const base = target.split("/").pop() ?? target;
  for (const raw of patterns) {
    const pattern = expandHome(raw, home);
    if (!pattern.includes("/")) {
      if (globToRegExp(pattern).test(base)) return true;
      continue;
    }
    const regex = globToRegExp(pattern.startsWith("/") ? pattern : pattern.replace(/^\.\//, ""));
    if (regex.test(pattern.startsWith("/") ? target : relative)) return true;
    // `~/.ssh/**` should also hide `~/.ssh` itself.
    if (pattern.endsWith("/**") && (pattern.startsWith("/") ? target : relative) === pattern.slice(0, -3)) return true;
  }
  return false;
}
