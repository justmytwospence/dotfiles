# Coding agents

Five harnesses run side by side, each in its own herdr pane: **Claude Code**,
**Codex**, **Antigravity CLI** (`agy`), and the multi-model **pi** and
**opencode**. A skill, an instruction or an MCP server is written once here and
reaches all five.

- **Skills** live in `~/.agents/skills`, the cross-vendor directory Codex, pi,
  opencode and Antigravity CLI read with no configuration. Claude Code reads only
  `~/.claude/skills`, which is a symlink to it (`home/private_dot_claude/symlink_skills`);
  Antigravity App and IDE also get it through `home/private_dot_gemini/config/skills.json.tmpl`.
  Personal skills every project needs are authored in `home/dot_agents/skills/<name>/` and
  written there by chezmoi; personal skills only some projects need live in
  `justmytwospence/agent-skills` and are installed into those projects with `npx skills add`
  and committed there, like third-party project skills; third-party ones are commit-pinned archives with checksums in
  `home/.chezmoiexternal.toml.tmpl`. Update their URL and checksum, review the scoped
  diff, then apply the skill target. There is no separate global skill installer. A reusable chezmoi skill is installed locally
  at `.agents/skills/chezmoi`, with a Claude Code bridge at
  `.claude/skills/chezmoi`. Project-specific dotfiles policy and machine synchronization
  live in the repo's `AGENTS.md` (`CLAUDE.md` links to it); together these replace
  the former global `dotfiles-sync` skill.
- **Instructions**: `home/dot_agents/AGENTS.md` is the single source. Codex
  (`~/.codex/AGENTS.md`), Claude Code (`~/.claude/CLAUDE.md`), Antigravity
  (`~/.gemini/config/AGENTS.md`), pi (`~/.pi/agent/AGENTS.md`) and opencode
  (`~/.config/opencode/AGENTS.md`) read it through symlinks to
  `~/.agents/AGENTS.md`. Each tool loads only its own global path, so edit the
  one file. Nothing else may write instructions or skills: Codex desktop's
  "import from other agents" sync and the Claude Cowork plugins are pinned off
  (`CODEX_PINS` in `home/lib/agent_settings.py`).
- **MCP**: `home/dot_config/mcp/mcp.managed.json` declares the set; `mcp.json.tmpl` renders it to
  `~/.config/mcp/mcp.json`, which pi reads through the `~/.pi/agent/mcp.json` symlink; `opencode.jsonc.tmpl` renders opencode's `mcp`
  block from it; `home/modify_private_dot_claude.json`,
  `home/private_dot_codex/modify_private_config.toml` and
  `home/private_dot_gemini/config/modify_mcp_config.json` merge it into `~/.claude.json`,
  `~/.codex/config.toml` and
  `~/.gemini/config/mcp_config.json`, leaving
  every other server and setting alone. The chrome-live npm package is pinned in
  `mcp.managed.json`; update its exact version deliberately. Edit mcp.managed.json,
  `chezmoi apply`. A server
  with `"hosts": ["nuc"]` exists only on those machines (chezmoi `.host`): everywhere else
  every harness gets it disabled (Claude Code and Antigravity: omitted), so a server that needs a local
  service or command does not fail on the other machines.
  Every server here is user scope in every harness, because all five defer MCP tools
  (Claude Code's tool search, Codex's `tool_search`, pi's codemode), so a long list costs no
  context. A repo's own servers (the homelab's komodo and grafana, ifs-journal's neon, the
  mobile app repos' `mobile`) are committed in that repo's `.mcp.json` (Claude Code; pi reads
  it through the `pi-mcp-json` plugin) and `.codex/config.toml`, never declared here. Claude
  Code approves committed `.mcp.json` servers through `enableAllProjectMcpServers` in its
  managed settings. A server removed from this file goes in `RETIRED_MCP`
  (`lib/agent_settings.py`) so the merges delete it from the live files. Signing in
  stays interactive: `/mcp` in Claude Code, pi and `agy`, `codex mcp login <name>`,
  `opencode mcp auth <name>`. Antigravity's OAuth callback URI is
  `https://antigravity.google/oauth-callback`, so pre-registered Authelia clients
  (`*-mcp` in homelab) must allowlist that redirect URI. Claude Desktop gets remote servers from claude.ai's
  connectors (Settings > Connectors), not from this repo: the homelab servers need a
  pre-registered OAuth client, which no stdio bridge (mcp-proxy, mcp-remote) can use.
- **Browsers** ("Browsers" below): agents work without raising a window: `chrome_live`, headless
  and temporary, for signed-out pages on a Mac; the agent Chrome on a Mac (one profile for every
  project, separate from the personal Chrome) through `agent-shoulder` for sign-ins and work the
  user watches; `telebrowser` for autonomous work on the NUC.
- **Settings the harnesses rewrite**: `~/.claude/settings.json`,
  `~/.codex/hooks.json`, `~/.gemini/antigravity-cli/settings.json`,
  `~/.gemini/config/hooks.json` and `~/.pi/agent/settings.json` are merges of
  the repo's `*.managed.json` with the live file (README "Files programs
  rewrite"). So `pi install <pkg>` or a new Claude setting shows up in
  `chezmoi diff`, not in git: to keep it everywhere, put it in the managed
  file. Local-path pi packages (a checkout under test) are left in place.
  Antigravity CLI uses sparse persistence (stripping keys equal to their system
  defaults at startup), so `settings.managed.json` writes only non-default
  settings (`altScreenMode`, `enableTerminalSandbox`, `editorMode`,
  `vimInsertFirst`, `notifications`, `showTips`, `showFeedbackSurvey`,
  `statusLine`, `permissions`) and enforces desired defaults (`colorScheme` =
  terminal, `useG1Credits` = false, `allowNonWorkspaceAccess` = false,
  `copyOnSelect` = true) by removing drifted keys via `_unset`; interactive
  `permissions` rules union-merge so TUI "Always allow" approvals survive.
- **Hermes Desktop (Macs)**: `~/Library/Application Support/Hermes/connections.json`
  merges the neighboring `connections.managed.json` through `home/lib/hermes_settings.py`.
  The repo owns the Homelab URL (`https://hermes.spencerboucher.com`), name, OAuth
  mode, and primary launch default. Other connections, last-used state, and
  machine-local authentication survive. Tokens and browser sessions are never
  tracked; sign in to Homelab once on each Mac. Quit Hermes before applying and
  reopen afterward. Unsupported registry versions and endpoint/id collisions fail
  closed rather than replacing app state. Tests: `bin/test test_hermes_settings`.
- **herdr**: `herdr integration install <harness>` lets herdr report each agent's
  state ([herdr.md](herdr.md)).
- **Claude subscription billing**: pi and opencode reach Claude through the
  Pro/Max subscription (pi-anthropic-auth, @ex-machina/opencode-anthropic-auth),
  but a request not shaped as Claude Code is billed per token to extra usage.
  Extra usage stays off on the Claude account (claude.ai/settings/usage), so such a
  request fails instead of being billed; nothing is billed at API rates.
  anthropic-billing-guard, which only warned after the fact, was retired on
  2026-10-31. Claude Code's workflow cost
  warning stays on (its "Allow once" writes `skipWorkflowUsageWarning: true` into
  the live settings; delete it there).
- **Next-prompt suggestions**: Claude Code's prompt suggestions are pinned on
  (`promptSuggestionEnabled`); pi-next-prompt reproduces
  them ([plugins.md](plugins.md)), shown only when one next step is obvious.
  Codex has none: its hooks can add model context, block, or start a new turn,
  but nothing can put text in the composer (its grey composer text is a fixed
  placeholder, [openai/codex#10562](https://github.com/openai/codex/issues/10562)).
  Revisit when [#17341](https://github.com/openai/codex/issues/17341) (a composer
  suggestion API for plugins) lands; the native version,
  [#14041](https://github.com/openai/codex/issues/14041), was closed unplanned.
- **Pi through PiFi**: the zsh `pi()` function (`home/dot_zsh/functions.zsh`) runs
  `pifi run -- "$@"` wherever `pifi` is on PATH (the desk Mac, through the
  `~/.local/bin/pifi` wrapper; see plugins.md "PiFi's CLI and clients"), else plain
  `pi`; both with Node's heap raised to 16 GB. PiFi holds the session, so the terminal
  is only a view: closing it leaves Pi running, and `pifi tui` (Zellij `prefix a`, tmux
  `prefix S`) opens it again anywhere. `pifi run` passes through to plain `pi` for
  `--print`, `--mode`, subcommands, without a TTY or without a host agent on the
  machine; `PIFI_RUN=0 pi` opts one session out.
- **Worktrees**: every checkout, whoever makes it, lives in
  `<project>/.worktrees/` (see "Worktrees" below).
- **CORAL** (`coral`, autonomous multi-agent runs against a grader): the CLI is a
  `uv` entry in the Brewfile, pinned to a release tag (not on PyPI); its four
  skills are project-local, not part of the global chezmoi externals. In a project's root, run
  `npx skills add Human-Agent-Society/CORAL -s coral-quickstart setting-up-coral creating-a-coral-task running-coral-experiments -a codex claude-code -y`
  and commit `.agents/skills`, `.claude/skills`, and `skills-lock.json`. Its Claude Code
  and Codex plugins go unused: they ship the same skills again plus a
  SessionStart install check. `home/dot_config/coral/agents.yaml` binds one runtime
  per harness (`claude` default, `codex`, `opencode`, `pi`) on that harness's
  default model; `coral agents doctor` pings each to check auth.
- **opencode comes from pnpm** (`pnpm add -g --allow-build=@opencode/cli @opencode/cli`),
  not Homebrew, whose bottle has crashed at startup; `--allow-build` lets the
  postinstall fetch the real binary while still honoring the 7-day release cooldown.
- **Local models** (pro Mac): MTPLX and llama.cpp behind llama-swap on `:8000`
  (`home/dot_config/llama-swap`, the LaunchAgent), providers `mtplx` and `local-gguf` in
  pi's `models.json` and `opencode.jsonc`; choices, installation and verification
  are in [local-models.md](local-models.md). LM Studio stays installed for trying
  models by hand but serves no managed route.
  Never let `mtplx start pi|opencode` write those configs: chezmoi owns them.
- **Credentials are never tracked.** Each harness keeps its own
  (`~/.claude/.credentials.json`, `~/.codex/auth.json`,
  `~/.local/share/opencode/auth.json`, `~/.pi/agent/auth.json`); this repo is
  public. Sign in per machine: `claude` then `/login`, `codex`, `pi` then
  `/login`, `opencode auth login`. API keys: README "Secrets".
- **Which subscription works where.** OpenAI: pi and opencode sign in with the
  ChatGPT subscription, which OpenAI permits in third-party harnesses. Anthropic:
  Claude Code uses the Max plan directly; pi and opencode reach it through
  community auth plugins that present the session as first-party. Anthropic's
  terms reserve OAuth for "ordinary use of Claude Code and other native Anthropic
  applications", and unmasked third-party traffic bills to extra usage at API rates,
  which is what you see if a plugin stops working after an upstream change.
  Google: pi and opencode sign in natively with the Google AI Ultra plan (pilot
  through 2027-01-09; https://ai.dev/connect): pi `/login google-ai-ultra`
  (provider `google-ai-ultra`, pi 1.9+), opencode `/connect`, Google AI Ultra plan
  (provider `google-ai-plan`, opencode 2.5+). It is a separate monthly allowance,
  not Antigravity's, and Google ends the sign-in every 7 days. Never reuse an
  Antigravity login or plugin (the retired antigravity-auth): that breaks
  Antigravity's terms. The sign-in is bound to the machine that made it, so sign in
  on each host; on the NUC, forward the callback port or paste the final
  `http://127.0.0.1:...` URL back.

## SSH to the NUC

One name, `nuc`, for everything (host and user in the hand-kept `~/.ssh/config`, key and
session policy in `home/private_dot_ssh/private_config.d/private_00-plain-keys`, Macs).
Forwards follow the session type, not the alias:

- A login shell (`ssh nuc`, Raycast's NUC shell) forwards the Mac clipboard for cc-clip
  (18339). Only one shell at a time can hold that port.
- A command or tunnel (`ssh nuc <cmd>`, `ssh -t nuc herdr`, `ssh -N`, `bin/land`'s sync)
  gets no configured forwards, never prompts, never shares a connection and fails when a
  forward it asked for cannot open.
- A tool that needs a forward asks for it on its own command line (`rex-nuc-tunnel`'s `-L`,
  `agent-shoulder share`'s `-R`); a new tool does the same, never another Host alias.

`modify_private_config.tmpl` removes the old unconditional forwards (cc-clip and the
retired claude-notify) from the hand-kept `nuc` and `nuc-mdns` stanzas and leaves the rest
of that file alone.

## Browsers

Autonomous work stays out of sight; a window comes to the front only when the user asked to
watch, is handed something to review, or has to act in the page.

| Need | Tool |
|---|---|
| Click through, check or profile a page without a sign-in (Mac agent) | `chrome_live` MCP: `--isolated --headless`, no window |
| Pages behind a sign-in, or work the user watches (Mac or NUC agent) | `agent-shoulder` and the `shoulder` skill |
| Autonomous NUC work, or downloads that must land on the NUC | `telebrowser` MCP (NUC only; its own profile, no Touch ID sign-in) |
| Mockups and pages an agent made | terminal-browser |
| Just show the user a page | `open -a "Google Chrome" <url>` on a Mac; a `nuc.lan` link from the NUC |

**agent-shoulder** (`home/dot_local/bin/executable_agent-shoulder`, Macs and NUC) wraps
[shoulder](https://github.com/boldsoftware/shoulder) (`~/.local/bin/shoulder`, Macs only,
a pinned release in `.chezmoidata/macos-tools.json` installed as a chezmoi external).

- **Profiles:** every project shares one agent Chrome profile on each Mac, in
  `~/Library/Application Support/Agent Shoulder/profiles/agent`, so a site is signed in to
  once per Mac, not once per project. Sessions still record their project (`project-<repo>`
  for `~/Projects/<repo>` and its worktrees, `repo-<hash>` for any other repository) and
  only the project that started a session can use it. Outside git a session gets a
  throwaway profile in its state directory. Profiles never sync between Macs and are not
  backed up on purpose (live session cookies). The per-project profiles used until
  2026-12-17 (`profiles/project-*`, `profiles/repo-*`) are removed by `converge/retired.sh`
  once their Chrome has quit.
- **Sessions:** `agent-shoulder start` (Mac) starts or reuses the agent Chrome
  (`--user-data-dir` on its profile, `--remote-debugging-port=0`, `--no-startup-window`: no
  window of its own), then opens one window over CDP with one blank tab, in the background
  (`Target.createTarget` with `newWindow`, `background` and `forTab`), and shares exactly that
  tab. `shoulder browser` cannot do that (`-tabs new` opens a tab in front, `-tabs current`
  guesses), so the helper runs the pinned binary's server the way its CLI does:
  `shoulder __serve <dir>` with a `config.json`, then `POST /ctl/browser?tabs=pick&pick=<tab
  target>` and `POST /ctl/share?transport=localhost` on the private control socket in
  `~/Library/Caches/shoulder/agent-<id>/`. That is not a public interface: check it on every pin
  bump. There is no fallback to another tab; a share that fails says so. It prints `ready <id>
  <project>` once shoulder's own state shows the tab, and stops on `agent-shoulder stop <id>`, a
  signal, the end of the share or the Chrome quitting. The share line (a capability URL) stays
  in `~/.cache/agent-shoulder/<id>/state.json` (0600, in a 0700 directory), with the window and
  page ids; agents call `agent-shoulder get|post <id> <endpoint>`, limited to the browser
  endpoints and to the project that started the session. However a session ends, it closes the
  tabs opened from it and its first page, never a page no share includes (a sign-in the user
  may be in the middle of), and quits its shoulder server; the agent Chrome keeps running for
  the next session and for the user.
- **Quiet and watched:** navigating, clicking, reading and screenshots work in a background
  window. Only `post focus` and `post open?show=1` bring it to the front, for work the user
  watches. Chrome opens a tab in the window it used last and cannot be told another, so an
  extra tab first needs its window in front (the helper focuses it, under a lock on that
  machine) and a plain or `background=1` `open` is refused. Two watched opens at once from a Mac
  and a NUC agent can still land in each other's window.
- **NUC:** `agent-shoulder pair` on the NUC records a single-use request (10 minutes) and
  prints `agent-shoulder share <id>` for the user to run on a Mac. The Mac asks the NUC
  for the project (`resolve`), starts the share like `start` (in the background too), then opens
  `ssh -T -R <socket>:127.0.0.1:<port> nuc '~/.local/bin/agent-shoulder receive <id>'`
  and sends the share code over stdin. The forwarded socket lives in the request's private
  directory on the NUC; only the agent listener is forwarded, never shoulder's control
  socket. The user's Ctrl-C in `share`, `agent-shoulder stop <id>` on the NUC, or the pair
  ending closes all of it.
- **Boundaries:** per-session tabs keep agents out of each other's way. All sessions share
  the agent profile's cookies and storage, and everything runs as the same Unix user: it is
  not a sandbox (it never was: per-project profiles only cost a sign-in per project). The NUC never
  reaches a Mac except through a share the user started.
- **Recovery:** Ctrl-C ends a `share`. The agent Chrome is a separate Chrome app instance
  with its own Dock icon and none of the personal sign-ins; the next session starts it again
  after it quits. When it is running without remote debugging (after `manual`, or opened by
  hand), `start` quits it with SIGTERM (it checks the process is Chrome on exactly that
  profile) and relaunches it with `--restore-last-session`, so nobody is asked to quit it.
  It leaves it alone for five minutes after `manual` (`locks/agent.manual`), so a manual
  sign-in is not cut short. Stale state goes away on the next `start`, `share` or `pair`.
- **Sign-ins:** reuse existing signed-in state. Agents try
  `agent-shoulder login <id> <host> <harness>` first, announcing the host, harness, project
  and reason. The helper uses the user's Bitwarden login, approved with Touch ID, without the
  agent or the NUC seeing it.
  The request (`login.req` in the session's private directory; for a NUC session relayed as
  one JSON line over the share's `ssh -R ... receive` stdio, after the Mac's `hello`) names
  only the host and the harness. The Mac with the browser checks the agent's current tab is
  `https://<host>/...` with no query or fragment, then runs
  `~/.local/libexec/agent-shoulder-login.mjs` under the newest nvm Node with a minimal
  environment. It opens that page in a background window of the agent Chrome no agent shares, finds
  the first step (an empty username or email field, or a current password) in the page or a
  same-site frame (same registrable domain; the exact host on shared hosts such as
  `github.io`), pins that document and runs
  `aac-touchid run --env LOGIN_USER=bw://<host>#username` (password and URI likewise, no
  `--remember`) with itself as the command. That worker checks the item's URI is on the same
  site, re-attaches to the pinned document and works forward through at most six steps
  (username, password, one-time code), each sent once, filling in an isolated world (the
  values are CDP arguments, never source). Forms post to the same site; a submission that
  would put fields in a URL is cancelled. At a code step it asks once more, for
  `bw://<host>#totp` only, and a child of `aac-touchid` fills the code itself. If the page
  leaves the site it stops, and leaves it in the background. A page that asks for nothing more is
  closed unseen; one that wants a device code, a passkey or a captcha comes to the front for the
  user, who finishes there: no second sign-in page is opened. The panel names the source first
  (`NUC · pi · <project>`), because `aac-touchid` cuts that line at 40 characters. A locked or
  closed Mac also reads as `not_approved`. The agent gets one status
  (`submitted`, `manual_required`, `not_approved`, `origin_mismatch`, `unavailable`,
  `unknown`); one sign-in at a time per Mac, cancelled when the agent's tab moves, its
  `login` ends or the session stops. The site gets the password and every session shares the
  result; anything running as the same user could still reach the debug endpoint, so this
  keeps secrets out of agents' context, tabs, logs and the NUC, not out of a hostile local
  process.
- **Where a sign-in is approved:** always on the Mac with the browser, since that is where the
  cookies must go. `aac` on the NUC asks whichever Mac was used last, but routing a browser login
  that way would only move the credential, not the sign-in.
- **Signing in by hand:** `agent-shoulder signin <id> <url>` (Mac) opens an https page (or
  `http://localhost`) in front, in a new window of the agent Chrome. It is for pages `login`
  cannot do, instead of `login`, not after it. No share includes that window, so the user signs
  in there with the Bitwarden extension while the agent waits on its own tab for the signed-in
  page; the cookies reach every agent tab. Nothing is restarted.
- **Manual mode:** only for sites that refuse automated browsers (Google):
  `agent-shoulder manual <id>` quits the agent Chrome itself (refusing while another
  session uses it), and reopens it with its tabs and without remote debugging. The next
  `start` restores automation. Agents must not use the extension or bypass a denied Touch
  ID request.
- **Bitwarden extension:** on the next launch of a persistent project Chrome on a Mac, a
  profile-local external extension manifest requests the signed Chrome Web Store extension.
  This does not touch personal Chrome or throwaway profiles. Enable the extension when
  Chrome prompts and sign in to Bitwarden once per Mac in the agent Chrome. If
  Chrome remembers an uninstall and no longer prompts, reinstall from the
  [official Chrome Web Store listing](https://chromewebstore.google.com/detail/bitwarden-password-manager/nngceckbapebfimnlniiiahkandclblb).
  Keep autofill on page load off, and set its vault timeout short (Settings > Account
  security > Vault timeout: 1 minute, action Lock): an unlocked extension in a debug-enabled
  browser is not isolated from local automation, and the short timeout keeps it locked
  except while the user is filling a sign-in.
- **Checks:** `bin/test test_agent_shoulder` (fakes, no browser; it also runs
  `home/lib/test_agent_shoulder_login.mjs` with Node). `bin/smoke-agent-shoulder`
  is live and opt-in: `--binary <download>` before landing a change (local checks with the
  checkout's helper), `--installed` after landing (adds the NUC round trip), and
  `--login-fixture` with either (bringing windows to the front on purpose, and the login helper's
  real prepare and worker against a loopback form, with a fake approval and synthetic values,
  plus `manual`). It opens real Chrome windows on disposable profiles and removes them, and fails
  when one comes to the front by itself or a blank tab is left over. Switching to that Chrome
  yourself during a run counts as a failure too.
- **Pin bump:** take the release's `shoulder_darwin_arm64` and `shoulder_darwin_amd64`
  digests (`gh api repos/boldsoftware/shoulder/releases/tags/<tag> --jq '.assets[]|[.name,.digest]'`),
  update `shoulder` in `.chezmoidata/macos-tools.json`, check the share line, the
  agent API and the control calls against the new release's `guide.go`, `main.go` (what the CLI
  writes and posts), `server.go` and `browser.go`, run
  `bin/smoke-agent-shoulder --binary <download> --login-fixture`, then land.

## Bitwarden credentials

Agents get vault items one at a time through Bitwarden Agent Access (`aac`, skill `agent-access`). Each Mac runs `aac-touchid` under launchd (`com.justmytwospence.aac-touchid`, pinned in `home/.chezmoidata/aac_touchid.json`); it shows every request as an approval panel naming the agent, the item and the reason, then asks for Touch ID, so no agent can approve its own. The NUC runs only the `aac` client and asks a Mac. Browser sign-ins go through `agent-shoulder login` (Browsers above), which asks for the login on the Mac with the browser, so the credential never reaches the agent or the NUC.

There is no setup step. Each Mac's listener keeps its own `aac` paired, plus the ssh hosts listed for it under `pairSsh` in `home/.chezmoidata/aac_touchid.json` (the NUC, under both Macs); it checks on start and every 30 minutes and re-pairs anything stale. On the NUC, `aac` asks whichever Mac had keyboard or pointer input most recently, since that is where you can touch the sensor; `aac` is a wrapper around the real `aac-bin`. If `bw` is not logged in, the first request's dialog asks for the API key, then the master password. The first request after a restart or 8 idle hours asks for the master password in a native dialog. Only type it into a dialog that follows a request you expected.

## Project policy ownership

Chezmoi owns no project's policy. Where harnesses read a project file that
others read too, the owning repository commits it: `.claude/settings.json`,
`.codex/config.toml` and `.opencode/opencode.jsonc`, preserving unrelated
settings and MCP configuration. There is no directory-grant exception to this
ownership rule and no ongoing repository-name inventory in dotfiles.

Pi is different: only Pi reads its per-project plugin settings, so they live in
`~/.pi/agent/projects/home/<main checkout path under ~>/` (`tool-gate.json`,
`tool-gate-rules.md`, `issues.json`, `pi-ship.json` and the other plugins'
`<name>.json`), machine-local, not in the repository and not in chezmoi (this
repository is public; those files name private paths and approval rules). The
key is the main checkout's path, so every worktree, the Macs, the NUC and boxes
agree on it; the files themselves are per machine. The pi-plugins guide
"Project settings" has the layout. pi-tool-gate holds the agent's own writes to
this tree and to `~/.pi/agent/tool-gate.json`, so a session cannot loosen its
gate. The 2026-12-07 `retired` step runs `home/lib/migrate_pi_project_config.py`,
which merges what immediate `~/Projects/*` checkouts still carry (`.pi/`,
`.agents/` and `tool-gate.local.json` files) into that tree and deletes the
repository copies Git does not track; tracked copies stay until the repository
commits their removal. A second apply changes nothing.

PiFi starts and messages sessions (`pifi_start_session`, `pifi_stop_session`,
`pifi_send`). pi-herdr's orchestration is deprecated: chezmoi deploys
`~/.pi/agent/pi-herdr.json` with `"orchestration": false`, which leaves spawn,
send, interrupt and close out of its `herdr` tool (crew and terminal features
stay). It applies when Pi starts or reloads.

Chezmoi owns generic defaults in `home/.chezmoidata/agent_dirs.json` and the
global harness settings. Pi's directory guard is enabled on every host: the
checkout is readable/writable, other private roots require grants, writes
elsewhere are restricted to temp/cache roots, and direct writes to derived
configuration require editing its source. This is a tool boundary, not an OS
sandbox; yolo explicitly bypasses ask rules. Native sandbox defaults remain
limited to the existing `agentDirs.hosts`; this migration does not enable new
native restrictions on other hosts.

Pi's user file `~/.pi/agent/tool-gate.json` is deployed from
`home/private_dot_pi/private_agent/private_tool-gate.json.tmpl` with
`persistence.userWritable: false`: global persistent-save choices are
unavailable; edit chezmoi source to change user rules. Project saves go to the
project's file under `~/.pi/agent/projects`. Claude's `settings.local.json`
stays ignored; shared policy files for the other harnesses must not be globally
ignored.

Claude's managed permissions deny direct reads of listed credential files, `.env` and
`.env.local`, and the exact shell commands `env`, `printenv`, `export -p` and
`declare -x`. Its managed allow list no longer grants broad `env` or `printenv` access;
unrelated local Claude deny rules survive the settings merge. Pi's managed tool-gate
denies the same exact dump commands and direct reads of the listed credential files,
including in yolo mode. Its existing credential holds add protection in auto mode.

These rules reduce accidental disclosure, not enforce a shell sandbox: shell indirection
and other commands can still read or disclose credentials. Named environment lookups and
command-scoped `aac run` remain available.

Pi's global `redactToolResults: true` masks recognizable credentials with `[REDACTED]`
in newly completed tool results, including in yolo. Tool-gate runs before cache-guard's
classifier and saved output, session persistence and the next model request. This filter
cannot recognize every secret. It does not cover pasted prompts, tool arguments, streaming
updates, images, old sessions or files written directly by tools, including background logs.
Use `aac run` instead of pasting credentials.

Native path syntax differs:
- Claude uses `Read(~/Projects/NAME/**)`, `permissions.additionalDirectories`
  and `sandbox.filesystem.allowWrite` in its shared settings.
- Codex project profiles extend the generic global `self` profile. Every host
  defines `self`; outside native-policy hosts it only extends `:workspace`,
  without selecting a new global default or denying private roots. Trust remains
  a user decision (the existing marker-scoped MCP trust behavior is separate).
- OpenCode uses `{env:HOME}/Projects/NAME/**` resource keys, not tilde paths.
  `external_directory` allows access and ordered `edit` rules distinguish
  read-only from writable roots; these do not sandbox arbitrary shell access.
- Native APIs needing literal roots enumerate existing writable/readable
  `herdr-*` siblings in the owning repo. Adding a sibling requires updating those
  lists; Pi retains supported glob patterns.

### Safe retirement

`home/lib/retire_project_policy.py`, invoked by the dated `retired` provisioning step,
discovers immediate `~/Projects/*` checkouts. It checks replacements on each
machine, never assuming that a locally committed policy was published or reached
another host. Only verified tracked replacements authorize automated cleanup.
Old generated `.agents/tool-gate.json` must be entirely directory-only and
covered by the replacement; duplicate Claude local grants need equivalent shared
grants. Unrelated settings, comments, approvals and unmatched legacy grants stay.
Malformed files warn and stay unchanged. Tracked Codex/OpenCode files are never
rewritten by retirement.

An archived repository's unpublished local replacement permits retirement only
on that machine. In particular, if the NUC lacks the tracked focus-notify
replacement, its generated files/grants must remain; do not copy unpublished
policy there through dotfiles. Legacy Pi grants require corresponding tracked Pi
grants/rules before automatic cleanup. An excluded local policy is not enough:
the bio-discovery exception is a separately verified one-time manual migration.
Preview affected targets and scripts before applying; a second apply must not
change tracked project files or recreate generated policy.

## Worktrees

Every git worktree lives in `<repo>/.worktrees/<branch>` (slashes as dashes),
inside the main checkout and hidden by the global git ignore, so any harness,
herdr or a shell finds it with `git worktree list` and can open or remove
it. This repo itself uses no worktrees or branches: changes are committed on `main`
and published with `bin/land main` (AGENTS.md "Source and change workflow"). There is no shared script
for creating worktrees: each tool is configured, in its own config or
plugin, to put checkouts there.

| Creates worktrees | How it lands in `.worktrees/` |
|---|---|
| herdr `prefix+G` | popup in herdr's config: `herdr worktree create --path <repo>/.worktrees/<branch>`, opened as a grouped space; an existing worktree or branch is focused or opened instead |
| Zellij `prefix G` (`zj worktree`) | asks for a branch and runs `git worktree add <repo>/.worktrees/<branch>`, opened as a tab of the project's session; an existing worktree or branch is focused or opened instead |
| shell, agents | the `~/.agents/AGENTS.md` rule: Pi forks into one with `pifi_start_session` (`context=fork`), Claude Code uses `EnterWorktree`, anything else `git worktree add <project>/.worktrees/<branch> -b <branch>`; inside herdr, its skill's `herdr worktree create --path ...` |
| pi-herdr `where: "worktree"` (with `fork: true` to carry the conversation), pi-subagents `worktree: true` | pi-herdr passes the path and origin's default branch to herdr's `worktree.create`, then continues a forked conversation there as a child (the original session stays in the main checkout); pi-subagents runs `git worktree add` |
| PiFi | creates the checkout for `pifi_start_session` on a new branch (from the repo's default branch) and removes landed worktrees with their sessions and local branch (Settings › Sessions "Remove landed worktrees in every project"; `pifi workspaces remove-landed`); the tool, not the agent, ends a worktree's life |
| Claude Code `-w`, `EnterWorktree`, `isolation: "worktree"`, Claude Desktop sessions | inline WorktreeCreate/WorktreeRemove hooks in `settings.managed.json` (`git worktree add` on branch `worktree-<name>`; remove deletes that branch only if merged) |
| OpenCode v2 (`opencode run -w`, Desktop "New workspace") | `worktree.directory` in `opencode.jsonc` (`.worktrees`) |
| Codex app and CLI | off: Codex-managed worktrees go to `$CODEX_HOME/worktrees`, detached, with no setting to move them, so `features.worktrees = false` is pinned (`CODEX_PINS`) |

Not usable, because they have only one global location: herdr's sidebar "New
worktree" (`[worktrees] directory`; use `prefix+G`), Paseo's worktree isolation
(`~/.paseo/worktrees/<hash>/`), and Codex's managed worktrees
([openai/codex#10599](https://github.com/openai/codex/issues/10599)).

Branch names stay each tool's own (`worktree-<name>` from Claude Code,
`subagent/...` from pi-subagents).

## Planning

Plan in a strong model, implement in a cheaper one, optionally with two models
planning the same task in parallel.

- **pi**: [pi-plan-mode](https://github.com/justmytwospence/pi-plan-mode). `/plan
  [task]` (or `shift+tab`) opens one full-screen planner: Settings (planners A and
  B, effort, scout models, time limit; saved to `~/.pi/agent/pi-plan-mode.json`,
  seeded from `home/private_dot_pi/private_agent/pi-plan-mode.managed.json`, which
  only fills keys the file lacks, so a change made in Settings stays), Tools (Jev
  preselects per task), Planning and Review (each planner in its own lane;
  implement, merge, export), Implement (model, effort, keep or fresh context).
  Plans are saved locally, not automatically copied to Obsidian.
- **opencode** (`home/dot_config/opencode/`): `agent.plan` (Opus, xhigh) and
  `agent.build` (Sonnet, high), switched with Tab; `/multiplan <task>` runs the
  `planner-claude` and `planner-gpt` subagents in parallel (each with a read-only
  scout; `websearch` needs `OPENCODE_ENABLE_EXA=1`, set in `.zshenv`) and asks
  which plan to use or synthesize; `/implement-fresh` hands only the plan to a
  fresh `implementer`. The planner-to-implementer model mapping is kept by hand in
  both pi-plan-mode's config and these agent files.

## Defenestrator

The defenestrator throws spent 5-hour usage windows out and starts fresh ones, so heavy hours
split across as many windows as possible (weekly caps are unaffected). It lives in its own repo,
[justmytwospence/defenestrator](https://github.com/justmytwospence/defenestrator), and runs on
the NUC as the homelab stack `~/Projects/homelab/defenestrator` (a private ghcr image), not from
dotfiles. It replaced the systemd `defenestrator.timer` and the two scripts here on 2026-10-29;
`converge/retired.sh` removes the old units and scripts.

- The container uses the NUC user's subscription logins (`~/.claude`, `~/.codex`, mounted
  read-write so the CLIs can refresh tokens); both CLIs must stay logged in on the NUC
  (`claude` then `/login`; `codex login --device-auth`). Official CLIs only, never pi or another
  harness with the Anthropic subscription.
- State: `~/Projects/homelab/defenestrator/data/state` (`usage.jsonl`, `events.jsonl`, `history.jsonl`).
  `~/.local/state/defenestrator` is the pre-cutover copy and can be deleted.
- Board: Grafana `/d/defenestrator` (provisioned from homelab, source in the repo's
  `deploy/grafana`). Logs: `docker logs defenestrator`. Options (quiet hours, models, dry run)
  are environment variables in the homelab compose file; see the repo README.
