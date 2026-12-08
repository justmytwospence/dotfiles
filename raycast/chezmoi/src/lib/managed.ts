/** Parser for `chezmoi managed -f json -p all` and the source-name attributes chezmoi encodes in file names. */

export type EntryKind = "file" | "dir" | "symlink" | "script";

export interface SourceAttributes {
  encrypted: boolean;
  template: boolean;
  private: boolean;
  executable: boolean;
  readonly: boolean;
  exact: boolean;
  empty: boolean;
  external: boolean;
  create: boolean;
  modify: boolean;
  remove: boolean;
  symlink: boolean;
  script: boolean;
  once: boolean;
  onchange: boolean;
  before: boolean;
  after: boolean;
}

export interface ManagedEntry {
  /** Path relative to the destination directory, as chezmoi keys it. */
  name: string;
  target: string;
  source?: string;
  sourceRelative?: string;
  kind: EntryKind;
  attributes: SourceAttributes;
  tags: string[];
}

export type TypeFilter = "all" | "files" | "dirs" | "symlinks" | "scripts" | "encrypted" | "templates" | "modify";

export const TYPE_FILTERS: { value: TypeFilter; title: string }[] = [
  { value: "all", title: "All Entries" },
  { value: "files", title: "Files" },
  { value: "dirs", title: "Directories" },
  { value: "symlinks", title: "Symlinks" },
  { value: "scripts", title: "Scripts" },
  { value: "encrypted", title: "Encrypted" },
  { value: "templates", title: "Templates" },
  { value: "modify", title: "Modify Scripts" },
];

const PREFIXES = [
  "encrypted_",
  "executable_",
  "exact_",
  "external_",
  "private_",
  "readonly_",
  "empty_",
  "create_",
  "modify_",
  "remove_",
  "symlink_",
  "run_",
  "once_",
  "onchange_",
  "before_",
  "after_",
];

export function emptyAttributes(): SourceAttributes {
  return {
    encrypted: false,
    template: false,
    private: false,
    executable: false,
    readonly: false,
    exact: false,
    empty: false,
    external: false,
    create: false,
    modify: false,
    remove: false,
    symlink: false,
    script: false,
    once: false,
    onchange: false,
    before: false,
    after: false,
  };
}

/** Decode attributes from the last component of a source path (`private_dot_ssh`, `run_onchange_x.sh.tmpl`). */
export function parseSourceAttributes(basename: string): SourceAttributes {
  const attributes = emptyAttributes();
  let rest = basename;
  for (let guard = 0; guard < 32; guard++) {
    if (rest.startsWith("dot_") || rest.startsWith("literal_")) break;
    const prefix = PREFIXES.find((candidate) => rest.startsWith(candidate));
    if (!prefix) break;
    rest = rest.slice(prefix.length);
    switch (prefix) {
      case "run_":
        attributes.script = true;
        break;
      case "symlink_":
        attributes.symlink = true;
        break;
      default:
        attributes[prefix.slice(0, -1) as keyof SourceAttributes] = true;
    }
  }
  if (rest.endsWith(".tmpl")) attributes.template = true;
  return attributes;
}

function tagsFor(kind: EntryKind, a: SourceAttributes, isExternal: boolean): string[] {
  const tags: string[] = [];
  if (a.encrypted) tags.push("encrypted");
  if (a.template) tags.push("template");
  if (a.modify) tags.push("modify");
  if (a.create) tags.push("create");
  if (kind === "script") tags.push(a.once ? "run once" : a.onchange ? "run on change" : "script");
  if (kind === "script" && (a.before || a.after)) tags.push(a.before ? "before" : "after");
  if (kind === "symlink") tags.push("symlink");
  if (a.private) tags.push("private");
  if (a.executable) tags.push("executable");
  if (a.readonly) tags.push("readonly");
  if (a.exact) tags.push("exact");
  if (isExternal) tags.push("external");
  return tags;
}

export class ManagedParseError extends Error {
  constructor(message: string) {
    super(message);
    this.name = "ManagedParseError";
  }
}

/**
 * `isDirectory` tells directories from files for entries without type prefixes; the JSON output has no type field.
 */
export function parseManaged(json: string, isDirectory: (path: string) => boolean): ManagedEntry[] {
  let data: unknown;
  try {
    data = JSON.parse(json);
  } catch {
    throw new ManagedParseError("chezmoi managed did not return valid JSON");
  }
  if (typeof data !== "object" || data === null || Array.isArray(data)) {
    throw new ManagedParseError("Unexpected chezmoi managed output: expected a JSON object");
  }
  const entries: ManagedEntry[] = [];
  for (const [name, value] of Object.entries(data as Record<string, unknown>)) {
    if (typeof value !== "object" || value === null) continue;
    const record = value as Record<string, unknown>;
    const target = typeof record.absolute === "string" ? record.absolute : undefined;
    if (!target) continue;
    const source = typeof record.sourceAbsolute === "string" ? record.sourceAbsolute : undefined;
    const sourceRelative = typeof record.sourceRelative === "string" ? record.sourceRelative : undefined;
    const basename = (sourceRelative ?? "").split("/").pop() ?? "";
    const attributes = parseSourceAttributes(basename);
    let kind: EntryKind;
    if (attributes.script) kind = "script";
    else if (attributes.symlink) kind = "symlink";
    else if (isDirectory(source ?? target)) kind = "dir";
    else kind = "file";
    entries.push({
      name,
      target,
      source,
      sourceRelative,
      kind,
      attributes,
      tags: tagsFor(kind, attributes, !source),
    });
  }
  entries.sort((a, b) => a.name.localeCompare(b.name));
  return entries;
}

export function matchesType(entry: ManagedEntry, filter: TypeFilter): boolean {
  switch (filter) {
    case "all":
      return true;
    case "files":
      return entry.kind === "file";
    case "dirs":
      return entry.kind === "dir";
    case "symlinks":
      return entry.kind === "symlink";
    case "scripts":
      return entry.kind === "script";
    case "encrypted":
      return entry.attributes.encrypted;
    case "templates":
      return entry.attributes.template;
    case "modify":
      return entry.attributes.modify;
  }
}

export function countByKind(entries: ManagedEntry[]): Record<EntryKind | "encrypted" | "template", number> {
  const counts = { file: 0, dir: 0, symlink: 0, script: 0, encrypted: 0, template: 0 };
  for (const entry of entries) {
    counts[entry.kind]++;
    if (entry.attributes.encrypted) counts.encrypted++;
    if (entry.attributes.template) counts.template++;
  }
  return counts;
}
