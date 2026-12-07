#!/bin/bash

# @raycast.schemaVersion 1
# @raycast.title Dotfiles Status
# @raycast.mode fullOutput
# @raycast.packageName Dotfiles
# @raycast.icon 🏠
# @raycast.description Deploy checkout, worktrees, chezmoi drift here and the NUC's deployed commit (read-only)

# Read-only summary of docs/raycast.md's "Dotfiles health". Changes land with bin/land
# (Chezmoi extension: Custom Commands), never from here.
export PATH="/opt/homebrew/bin:/usr/local/bin:$HOME/.local/bin:/usr/bin:/bin:/usr/sbin:/sbin"
repo="$HOME/Projects/dotfiles"
cd "$repo" || { echo "No checkout at $repo"; exit 1; }

echo "== Deploy checkout ($repo)"
git fetch --quiet origin main 2>/dev/null || echo "(could not reach origin; showing the last fetch)"
branch=$(git branch --show-current)
read -r behind ahead < <(git rev-list --left-right --count origin/main...HEAD 2>/dev/null)
echo "branch: $branch   ahead of origin: ${ahead:-?}   behind: ${behind:-?}"
git log -1 --format='head:   %h %s (%cr)'
dirty=$(git status --porcelain -- home | wc -l | tr -d ' ')
[ "$dirty" = 0 ] && echo "home/:  clean" || echo "home/:  $dirty uncommitted change(s): apply is refused until they land"

echo
echo "== Worktrees"
git worktree list --porcelain | sed -n "s|^worktree $repo/.worktrees/||p" | while read -r wt; do
    changes=$(git -C "$repo/.worktrees/$wt" status --porcelain 2>/dev/null | wc -l | tr -d ' ')
    ahead=$(git -C "$repo/.worktrees/$wt" rev-list --count origin/main..HEAD 2>/dev/null)
    printf '  %-28s %s commit(s) ahead of main%s\n' "$wt" "${ahead:-?}" "$([ "$changes" = 0 ] || echo ", $changes uncommitted")"
done
[ "$(git worktree list | wc -l)" -gt 1 ] || echo "  (none)"

echo
echo "== chezmoi status (this Mac)"
out=$(chezmoi status 2>&1)
if [ -z "$out" ]; then echo "  converged"; else echo "$out" | sed 's/^/  /'; fi

echo
echo "== NUC"
nuc=$(ssh -o ConnectTimeout=5 -o BatchMode=yes nuc 'git -C ~/Projects/dotfiles log -1 --format="%h %s (%cr)"' 2>/dev/null)
if [ -n "$nuc" ]; then
    echo "  deployed: $nuc"
    [ "${nuc%% *}" = "$(git rev-parse --short origin/main)" ] && echo "  in sync with origin/main" || echo "  differs from origin/main ($(git rev-parse --short origin/main))"
else
    echo "  unreachable"
fi
