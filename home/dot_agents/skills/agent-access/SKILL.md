---
name: agent-access
description: "Get a login, password, API key or TOTP code from the user's Bitwarden vault with Bitwarden Agent Access (`aac`), one approved credential at a time, and store new logins and API keys there. Use when a command, script or sign-in needs a credential the user keeps in Bitwarden, or when you create an API key or account that must be kept. Prefer `aac run`, which injects the secret into a child process's environment so it never enters the conversation."
---

# Bitwarden Agent Access

`aac` asks the user's Mac for one vault item over an end-to-end encrypted tunnel. On the Mac,
`aac-touchid` runs in the background and shows each request as an approval panel naming you,
your machine, the item, the fields being released and your reason; the user picks Deny, Allow
once or Allow for a while, then confirms with a fingerprint (or Apple Watch). You never get the vault, only the item they
approve, and nothing you can type or click approves a request.

First run `command -v aac`. If it is missing, agent access is not set up where you are running
(for example inside a container); tell the user and do not look for credentials another way.
Never run `bw` yourself, and never read `~/Library/Application Support/aac-touchid`.

Adapted from Bitwarden's example skill (`bitwarden/agent-access`,
`examples/skills/agent-access`), corrected for aac 0.11 and changed to keep secrets out of
context.

## Rules

- Prefer `aac run`. It passes the secret to a child process through environment variables;
  the child can still log its environment, so trust and scope the command narrowly.
- Never print, echo, log or write a credential to a file, and never put one in a command line
  (`ps` shows argv). Reference the variable inside the child (`sh -c '... "$PGPASSWORD"'`).
- Never print a credential you read from a file or `.env` into the conversation; store it with `save:` instead, or `savefield:` for an API key (see below).
- Reuse the project browser’s existing sign-in. For a supported password login, use
  `agent-shoulder login <id> <host> <harness>` once before asking for manual sign-in (see the
  `shoulder` skill for the required announcement, eligibility and fallback). The Mac fills
  the form after Touch ID. Never fetch a browser password or drive the Bitwarden extension.
- Fetch a credential into context (`aac --domain ... --output json`) only when nothing else
  works. Tell the user first. Afterwards load the
  `scrub-credentials` skill and run `agent-scrub done` once the value is no longer needed.
- Ask for exactly what the task needs: one domain or item ID, the fields the command uses.
- Always pass `--domain "<item> | <agent> | <reason>"` (or `--id` the same way). The Mac's
  approval panel shows these three as rows, marked as your own claims:
  - `<agent>`: who you are, `<harness> · <project>`, e.g. `pi · homelab` or `claude · uplft`
    (project = the herdr space or repo name). No device name; the panel adds it.
  - `<item>`: the host the login is for, e.g. `github.com` (see Finding the item).
  - `<reason>`: a few words, under 80 characters, e.g. `check that gh is logged in`.
  Also say the same line in the session.
- The command waits while the user decides (the panel times out after 60 s; if the Mac is locked
  or its lid closed, the request first waits up to 50 s for it and the Mac shows a notification). The first request
  after the Mac restarts or idles 8 h also shows a master-password dialog there; use
  `--timeout 240` on such a first request. Never ask the user to type the master password
  into this conversation.

In Claude Code, `aac` runs outside the sandbox, so Claude Code asks the user before it runs;
that prompt and the Mac's panel are both expected.

## Check for a connection

```bash
aac connections list
```

Always run this before mentioning pairing. On the user's Macs and the NUC the Mac listener keeps
`aac` paired on its own, so a connection under "Remote Client" is normally already there: just
make the request, with no `--token`. A locked vault is not a pairing problem; it only adds a
master-password dialog on the Mac (use `--timeout 240`).

Only if there is no connection under "Remote Client" (or a request fails with exit 3), ask the user to run `aac-touchid pair <name-of-this-machine>`
on their Mac and give you the code it prints (`ABC-DEF-GHI`, valid 5 minutes). Pair while
making the first request; the Mac shows a panel to accept the pairing, then one for
the request. The connection is cached in `~/.access-protocol/` afterwards:

```bash
aac run --token <CODE> --domain example.com --env API_TOKEN=password -- ./script.sh
```

Do not keep a pairing token anywhere after use. With several cached connections, pick one with
`--session <fingerprint-prefix>` from `connections list`.

## Run a command with a credential

```bash
# Outline, scoped to one trusted command (use --timeout 240 for a first request)
aac run --timeout 240 --domain "outline | pi · dotfiles | access Outline" --env OUTLINE_API_KEY=password -- ./outline-command

# Map fields to the variables the program reads
aac run --domain "db.example.com | pi · homelab | open psql" --env PGUSER=username --env PGPASSWORD=password -- psql -h db.example.com

# Every field as AAC_USERNAME, AAC_PASSWORD, AAC_TOTP, AAC_URI, AAC_NOTES, ...
aac run --domain example.com --env-all -- ./deploy.sh

# A program that wants the secret on stdin, without putting it in argv
aac run --domain registry.example.com --env U=username --env P=password -- \
  sh -c 'printf %s "$P" | docker login registry.example.com -u "$U" --password-stdin'

# A specific item when several share a domain (ask the user for its item id)
aac run --id <vault-item-id> --env TOKEN=password -- ./script.sh
```

Fields: `username`, `password`, `totp`, `uri`, `domain`, `credential_id`. Notes are never
released. API keys are stored as the item's password or as a custom field (below).

## API keys in custom fields

An API key is often a hidden custom field on a login or secure note (`API Key`, `OPENAI_API_KEY`).
Ask for one field by name after the item with `field=`. Its value arrives as `password`:

```bash
aac run --domain "openai.com field=API_KEY | pi · homelab | list models" \
  --env OPENAI_API_KEY=password -- ./list-models.sh
```

- `NAME` is 1-64 of `A-Z a-z 0-9 _ . -`, matched ignoring case. Write a space in the vault's
  field name as `_` (`API Key` is `field=API_Key`).
- Along with the value come the login's username, URI and item id. The 2FA code and notes never
  come with it.
- Text, hidden and boolean fields can be read; linked fields cannot. Exit 4 with `why:` saying
  `no field NAME` means the item has no such field, or it is empty. Ask the user for the field
  name rather than guessing. `N fields named NAME` means it is ambiguous.
- A host finds logins only. A key on a secure note needs its name or item id
  (`--id <id> field=API_KEY` works too).
- `remember=` (e.g. `remember=15m`) is a suggestion: the panel preselects that window, and the
  user may still allow only once.
- It combines with `remember=`. A grant covers only what its panel named: an approved password does
  not release the item's fields, and the reverse.

### Several credentials: `aac-touchid run`

Where `aac-touchid` is installed (`command -v aac-touchid`; the Macs), a command can take `bw://`
references from its environment, an env file or `--env NAME=VALUE`. All its items are approved
on one panel. Prefer it to `aac run` where it is installed:

```bash
# .env.agent: references only, safe to commit
OPENAI_API_KEY=bw://openai.com#field:API_KEY
GH_TOKEN=bw://github.com
DATABASE_URL=postgres://${bw://db.internal#username}:${bw://db.internal#password}@db/app
```

```bash
aac-touchid run --env-file .env.agent --agent "pi · homelab" --reason "run evals" -- ./evals.sh
```

`bw://ITEM` is the password. `bw://ITEM#FIELD` takes `username`, `password`, `totp`, `uri`,
`domain`, `credential_id`, or `field:NAME` for a custom field. Optional flags are `--remember 10m`
and `--timeout`. At most 10 items per run.

```bash
aac-touchid run --env GH_TOKEN=bw://github.com --agent "pi · homelab" --reason "list PRs" -- gh pr list
aac-touchid run --env GH_TOKEN=bw://github.com --dry-run -- true   # shows the requests, asks nothing
```

- Passwords and custom-field values in the command's output are replaced by `<masked:NAME>`
  (also base64, URL- or JSON-encoded). That is a safety net, not permission to print secrets;
  never use `--no-mask` unless the user asks.
- On exit 4 it prints the Mac's reason itself ("the Mac says: ..."); do not send `why:` again
  and do not repeat the request.

## Finding the item

A host is matched on the hosts of login URIs, deterministically; never by part of a name or URI:

1. Logins with a URI on exactly that host, or named exactly that host (`www.` ignored).
2. Only if there are none, logins with a URI on a subdomain of it (`google.com` finds
   `accounts.google.com`). A subdomain never finds its parent: `api.openai.com` does not find
   a login saved for `openai.com`.

So ask for the host the user signs in on, usually the service's main domain (`openai.com`,
`github.com`), not the API host your command talks to. A URL also works (reduced to its host),
but a bare host is clearer on the panel. Something that is not a host (`GitHub`) falls back to
`bw`'s name search; prefer the host.

If the matching tier holds several logins, the request is denied as ambiguous (exit 4); ask the
user for the item id and use `--id`. If nothing matches (exit 4, not found), do not guess other
spellings in a loop: try the main domain once, then ask the user.

## Create, rotate or save a login, store an API key, or add 2FA

For a service the user asked you to sign up for, the Mac can create the login and generate its
password, then store its 2FA seed. Each write is its own panel and Touch ID. Both go in the item
part of `--domain`, before `| <agent> | <reason>`:

```bash
# Create a login with a generated passphrase and use it. Options: user=, url=<full url>.
aac run --domain "new:Uptime Kuma url=https://status.example.com user=admin | pi · homelab | create Uptime Kuma admin" \
  --env U=username --env P=password -- ./signup.sh

# Store the TOTP seed the service shows at enrollment and get the current code to confirm it
aac run --domain "totp:status.example.com secret=<BASE32> | pi · homelab | enroll 2FA" \
  --env CODE=totp -- ./confirm-2fa.sh
# or: totp:<item> uri=otpauth://totp/...?secret=...
```

- `rotate:<item>` replaces the password of an existing login with a generated one and returns
  username, new password and URI (never the old password, which stays in the item's history).
  Name the item by the host the user signs in on, as for a read
  (`rotate:speedtest.spencerboucher.com`); use an item id only when the host is ambiguous.
  It takes the same `words=`/`length=`/`symbols=` options as `new:`, and `user=<u>` to also set
  the login's username (when it is empty or wrong). Apply the new password to
  the service in the same `aac run` child, and tell the user if applying it fails.

  ```bash
  aac run --domain "rotate:speedtest.spencerboucher.com | pi · homelab | rotate admin password" \
    --env P=password -- ./set-password.sh
  ```
- `save:` stores a password that already exists as a new login. Use it only when the user asks
  to store an existing password and rotating is not wanted; prefer `rotate:`, because then you
  never see the password. Pass the value base64-encoded straight from its source, never typed
  in or printed (`tr -d '\n'` is required, GNU `base64` wraps lines). It returns username, URI
  and item id, not the password:

  ```bash
  aac connect --domain "save:Letterboxarr user=admin url=https://letterboxarr.example.com password64=$(printf %s "$PW" | base64 | tr -d '\n') | pi · homelab | store existing login" --output json
  ```
- `savefield:` stores an API key you just created (in a provider's dashboard, say) as a hidden
  custom field, so you never have to print it or keep it anywhere else. Store it the moment
  you have it.
  - **Existing item:** the field goes on the item, for example the user's own login for that
    service. Name the item as for a read.
  - **No item:** a login `<item>` is created in `Agent-created` that holds only the field. Its URI
    is `url=`, or `https://<item>` when `<item>` is a host. `user=` sets its username. `user=` and
    `url=` are ignored for an existing item.
  - **What comes back:** username, URI and item id, never the value. Pass the value base64-encoded
    straight from its source, as with `save:`. It may be 1-4096 bytes, with no newlines.

  ```bash
  aac connect --domain "savefield:openai.com name=API_KEY value64=$(printf %s "$KEY" | base64 | tr -d '\n') | pi · homelab | store new API key" --output json
  ```

  - **Replacing a key:** a stored value is never lost. If the field already holds another value,
    the old one is kept on the item as `NAME (replaced YYYY-MM-DD)` and the new value takes the
    name. To rotate a key, create the new one, `savefield:` it, switch whatever uses it, then
    tell the user they can revoke the old key and delete the archived field. Never delete keys
    or fields yourself.
  - **Same value:** if the field already holds that value, nothing is written and no panel is
    shown; `domain` is `unchanged`.
  - **Refusals:** two fields with that name, or a linked field.
- `ask:` has the user type or paste a key into the Mac's panel, for a key that exists only with
  them (in a dashboard you cannot reach, or in their head). Never ask the user to paste a key into
  this conversation: send `ask:` instead. It is stored exactly like `savefield:` (same item
  lookup, new login in `Agent-created` when there is no item, old values kept) and returns
  username, URI and item id, never the value. The user has 3 minutes, so use `--timeout 240`:

  ```bash
  aac connect --domain "ask:openai.com name=API_KEY | pi · homelab | store the key you just created" --timeout 240 --output json
  ```

- Password format: leave it to the default, a passphrase like
  `Violet-Shrug0-Broken-Lantern-Mosaic-Thirsty` (6 capitalized words, `-`, one digit), unless the user says otherwise or the site rejects it.
  Then use `words=3-20` for a longer passphrase, or `length=12-128` (default 24) and/or
  `symbols=no` for a random password. `words=` cannot be combined with the other two.
- Name the item after the service as the user would call it (`OpenReader`, `Uptime Kuma`),
  not its host, and always pass the sign-in address as `url=`. Later reads and `totp:` find it
  by that host (`--domain status.example.com`).
- `new:` is refused if an item with that name or a login for that host already exists. The
  login goes in the vault folder `Agent-created`. Later, read it normally (`--domain <item>`).
- `totp:` works only on a login in `Agent-created` without a seed, and never overwrites one.
  `<item>` is one word (domain, name without spaces, or item id). It returns the username and
  current code only. HOTP is not supported.
- The seed sits in `aac`'s argv while it runs: pass it straight from where you read it, and
  never print, store or repeat it. If a panel is refused, do not retry within 60 s.

## Errors

| Exit | Meaning | Do |
|---|---|---|
| 1 | General error | Read stderr |
| 2 | Connection failed | The relay is unreachable or the Mac is asleep or offline; tell the user |
| 3 | Handshake failed, bad pairing code, or no answer in time | Ask the user whether they saw a panel. If the pairing is stale, clear with `aac connections clear sessions` and ask for a new `aac-touchid pair` code |
| 4 | Denied, not found, ambiguous, or vault locked | Run `aac connect --domain "why:" --output json` once; it says why in `domain` (no panel); `aac-touchid run` already prints this. If the reason is not something you can fix, ask the user; do not repeat the request. A repeat within 60 s is refused without a prompt |
| 5 | Fingerprint mismatch | Stop and tell the user; do not retry |
