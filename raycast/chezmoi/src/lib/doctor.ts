/** Parser for the `chezmoi doctor` RESULT / CHECK / MESSAGE table. */

export type DoctorResult = "failed" | "error" | "warning" | "info" | "ok";

export interface DoctorRow {
  result: DoctorResult;
  check: string;
  message: string;
}

export const DOCTOR_ORDER: DoctorResult[] = ["failed", "error", "warning", "info", "ok"];

export const DOCTOR_TITLES: Record<DoctorResult, string> = {
  failed: "Failed",
  error: "Errors",
  warning: "Warnings",
  info: "Information",
  ok: "OK",
};

const RESULTS = new Set<string>(DOCTOR_ORDER);

export function parseDoctor(stdout: string): DoctorRow[] {
  const rows: DoctorRow[] = [];
  for (const line of stdout.split("\n")) {
    const match = /^(\S+)\s+(\S+)(?:\s+(.*))?$/.exec(line.trimEnd());
    if (!match) continue;
    const [, result, check, message = ""] = match;
    if (!RESULTS.has(result)) continue;
    rows.push({ result: result as DoctorResult, check, message: message.trim() });
  }
  return rows;
}

export function groupDoctor(rows: DoctorRow[]): { result: DoctorResult; title: string; rows: DoctorRow[] }[] {
  return DOCTOR_ORDER.map((result) => ({
    result,
    title: DOCTOR_TITLES[result],
    rows: rows.filter((row) => row.result === result),
  })).filter((group) => group.rows.length > 0);
}

export function summarizeDoctor(rows: DoctorRow[]): Record<DoctorResult, number> {
  const counts: Record<DoctorResult, number> = { failed: 0, error: 0, warning: 0, info: 0, ok: 0 };
  for (const row of rows) counts[row.result]++;
  return counts;
}
