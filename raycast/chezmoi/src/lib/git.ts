/** Parsers for `git status --porcelain=v2 --branch` and a one-line `git log`. */

export interface GitState {
  branch?: string;
  detached: boolean;
  oid?: string;
  upstream?: string;
  ahead: number;
  behind: number;
  dirty: number;
  untracked: number;
  conflicted: number;
}

export function parseGitStatus(stdout: string): GitState {
  const state: GitState = { detached: false, ahead: 0, behind: 0, dirty: 0, untracked: 0, conflicted: 0 };
  for (const line of stdout.split("\n")) {
    if (line.startsWith("# branch.oid ")) {
      const oid = line.slice("# branch.oid ".length).trim();
      if (oid !== "(initial)") state.oid = oid;
    } else if (line.startsWith("# branch.head ")) {
      const head = line.slice("# branch.head ".length).trim();
      if (head === "(detached)") state.detached = true;
      else state.branch = head;
    } else if (line.startsWith("# branch.upstream ")) {
      state.upstream = line.slice("# branch.upstream ".length).trim();
    } else if (line.startsWith("# branch.ab ")) {
      const match = /\+(\d+) -(\d+)/.exec(line);
      if (match) {
        state.ahead = Number(match[1]);
        state.behind = Number(match[2]);
      }
    } else if (line.startsWith("1 ") || line.startsWith("2 ")) {
      state.dirty++;
    } else if (line.startsWith("u ")) {
      state.conflicted++;
      state.dirty++;
    } else if (line.startsWith("? ")) {
      state.untracked++;
    }
  }
  return state;
}

export interface LastCommit {
  hash: string;
  subject: string;
  date: string;
  author: string;
}

export const LAST_COMMIT_FORMAT = "--format=%h%x1f%s%x1f%cI%x1f%an";

export function parseLastCommit(stdout: string): LastCommit | undefined {
  const line = stdout.split("\n").find((l) => l.includes("\x1f"));
  if (!line) return undefined;
  const [hash, subject, date, author] = line.split("\x1f");
  return { hash, subject, date, author: author ?? "" };
}

/** Human warnings relevant before `chezmoi update`. */
export function updateWarnings(state: GitState): string[] {
  const warnings: string[] = [];
  if (state.detached) warnings.push("The working tree is on a detached HEAD; update will not pull a branch.");
  if (!state.upstream && !state.detached)
    warnings.push("The current branch has no upstream; update has nothing to pull.");
  if (state.dirty > 0) {
    warnings.push(
      `${state.dirty} uncommitted change${state.dirty === 1 ? "" : "s"} in the working tree (update stashes them while pulling).`,
    );
  }
  if (state.conflicted > 0) warnings.push("The working tree has unresolved merge conflicts.");
  if (state.ahead > 0) warnings.push(`${state.ahead} local commit${state.ahead === 1 ? "" : "s"} not pushed.`);
  return warnings;
}
