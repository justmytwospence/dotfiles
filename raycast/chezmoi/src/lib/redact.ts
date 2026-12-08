/** Redaction of secret-looking values in unified diffs. Best effort: it never replaces the encrypted-entry rule. */

export const MASK = "•••";

const KEYWORDS =
  "password|passwd|secret[_-]?key|secret|token|api[_-]?key|private[_-]?key|access[_-]?key|credentials?|authorization|auth";

/** `key: value`, `key = value`, `"key": "value"`, `export KEY=value`. Group 1 is the key and separator. */
const KEY_VALUE = new RegExp(`((?:^|[^A-Za-z0-9])[\\w.-]*(?:${KEYWORDS})["']?\\s*[:=]\\s*)(\\S.*)$`, "i");

const PEM_BEGIN = /-----BEGIN [A-Z0-9 ]+-----/;
const PEM_END = /-----END [A-Z0-9 ]+-----/;
const LONG_TOKEN = /[A-Za-z0-9+/_=-]{32,}/g;
const HEX_TOKEN = /^[0-9a-fA-F]{32,}$/;

function entropy(text: string): number {
  const counts = new Map<string, number>();
  for (const char of text) counts.set(char, (counts.get(char) ?? 0) + 1);
  let bits = 0;
  for (const count of counts.values()) {
    const p = count / text.length;
    bits -= p * Math.log2(p);
  }
  return bits;
}

function looksHighEntropy(token: string): boolean {
  if (HEX_TOKEN.test(token)) return true;
  if (!/[0-9]/.test(token) || !/[a-z]/.test(token) || !/[A-Z]/.test(token)) return false;
  return entropy(token) >= 3.5;
}

function maskKeyValue(content: string): string | undefined {
  const match = KEY_VALUE.exec(content);
  if (!match) return undefined;
  const value = match[2];
  // Keep structure that is not part of the secret: a trailing comma, or an already-masked value.
  if (value.includes(MASK)) return undefined;
  const trailingComma = /,\s*$/.test(value) ? "," : "";
  const index = match.index + match[0].length - value.length;
  return `${content.slice(0, index)}${MASK}${trailingComma}`;
}

function maskTokens(content: string): { text: string; count: number } {
  let count = 0;
  const text = content.replace(LONG_TOKEN, (token) => {
    if (!looksHighEntropy(token)) return token;
    count++;
    return MASK;
  });
  return { text, count };
}

const HEADER =
  /^(diff --git |index |--- |\+\+\+ |@@ |new file mode|deleted file mode|old mode|new mode|similarity index|rename |Binary files)/;

export interface RedactionResult {
  text: string;
  /** Number of lines that had a value replaced. */
  redactedLines: number;
}

/** Redact the content of a unified diff line by line; headers and hunk markers are left alone. */
export function redactDiff(diff: string): RedactionResult {
  let redactedLines = 0;
  let inPem = false;
  const out: string[] = [];
  for (const line of diff.split("\n")) {
    if (HEADER.test(line) || line === "" || line.startsWith("\\")) {
      out.push(line);
      continue;
    }
    const marker = line[0] === "+" || line[0] === "-" || line[0] === " " ? line[0] : "";
    const content = marker ? line.slice(1) : line;

    if (inPem) {
      if (PEM_END.test(content)) {
        inPem = false;
        out.push(line);
      } else {
        out.push(`${marker}${MASK}`);
        redactedLines++;
      }
      continue;
    }
    if (PEM_BEGIN.test(content) && !PEM_END.test(content)) {
      inPem = true;
      out.push(line);
      continue;
    }

    const keyed = maskKeyValue(content);
    if (keyed !== undefined) {
      out.push(`${marker}${keyed}`);
      redactedLines++;
      continue;
    }
    const tokens = maskTokens(content);
    if (tokens.count > 0) {
      out.push(`${marker}${tokens.text}`);
      redactedLines++;
      continue;
    }
    out.push(line);
  }
  return { text: out.join("\n"), redactedLines };
}
