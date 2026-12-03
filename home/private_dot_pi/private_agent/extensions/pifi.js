// PiFi enrolment: an interactive Pi started on this machine appears as a live session in
// PiFi when a host agent runs here (see PiFi's docs/terminal-sessions.md, "Sessions
// you start yourself"). It loads the extension from the build the local host agent runs (the
// dev deployment's checkout on the desk Mac, where scripts/deploy-dev.sh builds it), else from
// the installed PiFi CLI, and does nothing where PiFi is not installed. Matching the host
// agent's build keeps a Pi you started by hand on the same bridge as the sessions PiFi starts.
// PIFI_ENROLL=0 opts a single Pi out.
import { existsSync } from "node:fs";
import { pathToFileURL } from "node:url";

const CANDIDATES = [
  `${process.env.HOME}/Library/Application Support/pifi-app/packages/pi-runtime/dist/bridge/pifi-terminal.js`,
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
