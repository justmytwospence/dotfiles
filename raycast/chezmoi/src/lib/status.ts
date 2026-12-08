/**
 * Parser for `chezmoi status`.
 *
 * Column 1: difference between the last state chezmoi wrote and the actual state.
 * Column 2: difference between the actual state and the target state (what apply will do).
 * Codes: space (none), A (added), D (deleted), M (modified), R (script will run).
 */

export type StatusCode = " " | "A" | "D" | "M" | "R";

/**
 * conflict: changed locally and the source differs too (apply would overwrite, or chezmoi refuses)
 * pending: apply will change the target
 * scripts: apply will run a script
 * local: changed locally but already equal to the source
 */
export type StatusSection = "conflict" | "pending" | "scripts" | "local";

export interface StatusEntry {
  path: string;
  first: StatusCode;
  second: StatusCode;
  code: string;
  label: string;
  section: StatusSection;
  /** True when `chezmoi apply` has something to do for this entry. */
  applicable: boolean;
}

export const SECTION_ORDER: StatusSection[] = ["conflict", "pending", "scripts", "local"];

export const SECTION_TITLES: Record<StatusSection, string> = {
  conflict: "Modified Locally and Differs from Source",
  pending: "Will Change on Apply",
  scripts: "Scripts That Will Run",
  local: "Modified Locally, Matches Source",
};

const SECOND_LABELS: Record<string, string> = {
  A: "Will be created",
  D: "Will be removed",
  M: "Will update",
  R: "Script will run",
};

const FIRST_LABELS: Record<string, string> = {
  A: "Created locally",
  D: "Deleted locally",
  M: "Modified locally",
};

const CODES = new Set([" ", "A", "D", "M", "R"]);

export function describeStatus(first: StatusCode, second: StatusCode): string {
  if (first === " " && second === " ") return "No change";
  if (first === " ") return SECOND_LABELS[second] ?? `Unknown (${second})`;
  if (second === " ") return `${FIRST_LABELS[first] ?? `Unknown (${first})`}, matches source`;
  if (first === "D" && second === "A") return "Deleted locally, will be recreated";
  if (first === "M" && second === "M") return "Modified locally, differs from source";
  if (first === "M" && second === "D") return "Modified locally, will be removed";
  return `${FIRST_LABELS[first] ?? first}, ${(SECOND_LABELS[second] ?? second).toLowerCase()}`;
}

export function sectionFor(first: StatusCode, second: StatusCode): StatusSection {
  if (second === "R") return "scripts";
  if (second === " ") return "local";
  if (first === " ") return "pending";
  return "conflict";
}

export function parseStatus(stdout: string): StatusEntry[] {
  const entries: StatusEntry[] = [];
  for (const line of stdout.split("\n")) {
    if (line.length < 4 || line[2] !== " ") continue;
    const first = line[0];
    const second = line[1];
    if (!CODES.has(first) || !CODES.has(second)) continue;
    const path = line.slice(3);
    if (!path) continue;
    entries.push({
      path,
      first: first as StatusCode,
      second: second as StatusCode,
      code: `${first}${second}`,
      label: describeStatus(first as StatusCode, second as StatusCode),
      section: sectionFor(first as StatusCode, second as StatusCode),
      applicable: second !== " ",
    });
  }
  return entries;
}

export function groupBySection(
  entries: StatusEntry[],
): { section: StatusSection; title: string; entries: StatusEntry[] }[] {
  return SECTION_ORDER.map((section) => ({
    section,
    title: SECTION_TITLES[section],
    entries: entries.filter((entry) => entry.section === section),
  })).filter((group) => group.entries.length > 0);
}

export function countApplicable(entries: StatusEntry[]): number {
  return entries.filter((entry) => entry.applicable).length;
}
