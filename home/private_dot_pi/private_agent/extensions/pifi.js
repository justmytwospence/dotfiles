// PiFi enrolment: an interactive Pi started on this machine appears as a live session in
// PiFi when a host agent runs here (see PiFi's docs/terminal-sessions.md, "Sessions
// you start yourself"). It loads the extension from the installed PiFi CLI, and does
// nothing where PiFi is not installed. PIFI_ENROLL=0 opts a single Pi out.
import { existsSync } from "node:fs";
import { pathToFileURL } from "node:url";

const CANDIDATES = [
  "/opt/homebrew/lib/node_modules/@spencerboucher/pifi/dist/bridge/pifi-terminal.js",
  "/usr/local/lib/node_modules/@spencerboucher/pifi/dist/bridge/pifi-terminal.js",
  `${process.env.HOME}/.local/lib/node_modules/@spencerboucher/pifi/dist/bridge/pifi-terminal.js`,
];

export default async function pifi(pi) {
  const path = CANDIDATES.find((p) => existsSync(p));
  if (!path) return;
  try {
    const mod = await import(pathToFileURL(path).href);
    await mod.default?.(pi);
  } catch {
    // An incompatible or broken install must never break Pi.
  }
}
