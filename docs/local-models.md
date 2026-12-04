# Local models on the pro Mac

Three local choices, all behind llama-swap on `127.0.0.1:8000`. Model weights are
installed explicitly and validated locally; normal chezmoi apply does not
download them. The cloud default stays unchanged. Other hosts see the client
catalog but do not run these services.

| Provider / model ID | Choice | When to use it |
|---|---|---|
| `local-gguf/qwen4-35b-a3b` | Qwen4 35B-A3B (MoE, 3B active), GGUF UD-Q4_K_XL with MTP | Default local choice: fastest and strongest here; text and images; 256K context |
| `mtplx/mtplx-inkling-2-mini-optimized-speed` | Inkling 2 Mini (26B MoE, 3.4B active), NVFP4 experts with MTP | Fast alternative; text and images; 256K context |
| `local-gguf/nanbeige43-33b` | Nanbeige4.3 33B, GGUF Q4_K_M | Dense, text only, about 7x slower; kept pending use |

## Qwen4 35B-A3B (2026-12-04)

Released 2026-12-03 with day-0 llama.cpp support (v1.1.1). Third-party and
vendor-chart scores against the current routes:

| Model | AA Index v5 | Terminal-Bench 4.1 | DeepSWE |
|---|---|---|---|
| Qwen4-35B-A3B | 25 | 21.2 | 61.8 |
| Inkling 2 Mini | 20 | 5.6 | 48.2 |
| Qwen3.8-27B (retired) | 20 | 5.6 | 42.2 |
| Nanbeige4.3-33B | – | – | 65.5 |

Measured on this M5 Pro the same day with one harness (streaming, server
timings; five small Python tasks checked against unit tests, thinking on):

| | Qwen4 | Inkling 2 Mini | Nanbeige4.3 |
|---|---|---|---|
| Decode, short prompt | 62–72 tok/s | 56–57 tok/s | 9.5 tok/s |
| Prefill / decode at ~22K | 715 / 51 tok/s | 985 / 40 tok/s | 126 / 6.7 tok/s |
| Edit-style rewrite (2.5K out) | 70 tok/s | 42 tok/s | 46 tok/s (n-gram) |
| Tool round trip, thinking off and on | pass | pass | pass |
| Coding tasks passed | 5/5 (high), 5/5 (xhigh) | at least 4/5 (high) | 3/5 |
| Time per coding task | 40–75 s (high) | 55–200 s | 8–18 min |

At 97K tokens Qwen4 prefilled at 583 tok/s (under 3 min) and still decoded at
50 tok/s; Nanbeige manages ~78 and ~4 at 62K. Image input answered correctly.
Five tasks are a smoke test, not a benchmark. Qwen3.8-27B retired the same
day: Artificial Analysis marks it superseded by Qwen4, which beats it on every
agentic row. Whether Qwen4 also retires Inkling and Nanbeige is left to use.

## Earlier review (2026-11-21)

Reviewed 2026-11-21 against the open-weight models that fit 64GB of unified
memory. Vendor-reported agentic scores (Terminal-Bench 2.1 with Terminus 2,
DeepSWE with mini-swe-agent):

| Model | Terminal-Bench 2.1 | DeepSWE |
|---|---|---|
| Nanbeige4.3-33B | 80.9 | 65.5 |
| Qwen3.8-27B | 73.0 | 42.2 |
| Nemotron 3.5 Bolt 74B-A9B (IQ2) | 51.0 | – |
| Qwen3.6-35B-A3B | ~44.5 | ~0 |

Qwen3.8-27B stayed as the dense MTPLX route until 2026-12-04. The routes
retired on 2026-11-21 were Qwen3.6-35B-A3B (MTPLX), Nemotron 3.5 Bolt (Metal
GGUF), the LM Studio copy of Qwen3.8-27B (a duplicate of the MTPLX pack) and the
Qwen3.8-27B Quality Q8 pack (same model, higher precision, about 20 tok/s).
Larger MoE releases (Qwen3.8-Flash-Next, GLM-5.3-Flash, Hy4-flash) do not fit.

Candidates to revisit:

- **Qwen4-35B-A3B MTPLX pack** (`Youssofal/Qwen4-35B-A3B-MTPLX-Optimized-Speed`):
  unverified on release day. mlx-lm loads the whole n-gram table into memory
  (~32 GB peak), so llama.cpp, which reads it from SSD, serves Qwen4 for now.
- **Inkling 2 Mini DFlash2 draft**, new in llama.cpp v1.1.1: a possible
  llama.cpp route for Inkling.

Inkling 2 Mini (Thinking Machines, looped MoE) took the fast-sparse slot on
2026-11-23, once MTPLX 2.13 published a verified pack.

## Checking fit with llmfit

`llmfit` (Homebrew) scores models against this Mac: `llmfit system`, `llmfit
plan <model> --context 131072 --quant Q4_K_M --kv-quant q8_0` for a route's
memory budget, and `llmfit fit --json` to scan candidates. Its composite score
favours small fast models and knows nothing of agentic quality, and its speeds
are a bandwidth roofline (it assumes 307 GB/s; this M5 Pro measures ~430), so
use it for memory budgets and as a candidate list, not for selection. On
2026-11-23 it put the routes at 33 GB (Nanbeige, 131K, q8_0 KV) and 28 GB
(Inkling, 131K) of the 52 GB Metal budget. Qwen4 wired about 20 GB serving
97K tokens: three of four layers keep a fixed-size state, and the n-gram
table stays on disk. `llmfit bench`
against llama-swap fails (its warmup trips the concurrency limit of 1); time
streaming requests instead. `mtplx forge discover --query <name>` lists
MTPLX packs, which llmfit does not distinguish.

## Runtime behavior

llama-swap loads a model on demand and unloads it after 15 idle minutes. It
allows one resident model and one inference request at a time; competing
requests receive 429. Switching models unloads and loads weights, so the first
request can take much longer than later turns. See [the UI](http://127.0.0.1:8000/ui);
to release the current model when no request is active:

```sh
curl --fail --show-error -X POST http://127.0.0.1:8000/api/models/unload
```

Free memory matters more than the model: with other programs holding ~35GB
(a VM, a marimo kernel), Qwen3.8 27B refused a 23K-token prompt with HTTP 507
("insufficient memory ... after other apps free memory"). Inkling's smaller
footprint served it.

**Inkling 2 Mini (MTPLX)** runs the Optimized Speed pack (17.2GB) with MTPLX's
Sustained profile. Measured on 2026-11-23: 33-42 tok/s decode on a short coding
prompt; a 23K-token prompt prefilled at ~830 tok/s (28 s) and decoded at ~32
tok/s (~17 while a download competed for memory); a tool round trip and low
reasoning effort passed.

Do not run `mtplx start pi` or `mtplx start opencode`: they rewrite client
configuration owned by chezmoi.

**The llama.cpp routes** run llama.cpp's own macOS release build, pinned in
`home/.chezmoidata/local_models.json` (`llamaCpp`) and unpacked by a chezmoi
external into `~/.local/opt/llama.cpp`, not Homebrew's `llama-server`. Qwen4
needs v1.1.1, which Homebrew had not bottled; its formula builds against
Homebrew's older `ggml`, so `--HEAD` fails too. Bump the tag and sha256
together from the `llama-<tag>-bin-macos-arm64.tar.gz` asset.

**Qwen4 35B-A3B** loads shard 1 of unsloth's UD-Q4_K_XL. llama.cpp finds shard
2, the 11.5 GB n-gram ("engram") table, and with `--load-mode mmap --lazy-mode
on -ot per_layer_token_embd=CPU` reads it from SSD on demand instead of wiring
it. Heavy disk activity therefore slows decoding (31–41 instead of 62–72 tok/s
during a large cleanup). The MTP head is embedded: `--spec-type draft-mtp
--spec-draft-n-max 2` (unsloth's recommended depth; acceptance 0.6–0.8).
Context is 262,144 tokens with a q8_0 cache on the 10 attention layers;
output 65,536. Sampling is the card's thinking-mode set (temperature 1.0,
top-p 0.95, top-k 20). Thinking is graded through the template's
`reasoning_effort` (`off`, `low`, `high` default, `xhigh`); pi maps its levels
onto those and hides medium, which clamps to high. The template rejects
`enable_thinking=true` (what `--reasoning on` injects) together with
`reasoning_effort=off`, so pi sends `enable_thinking` alongside. Loading took
25 s warm and 3 min with a cold page cache, inside llama-swap's 300 s
health-check timeout.

**Nanbeige4.3 33B** is a dense Llama-architecture model run by Homebrew's
`llama-server`. It loads with 131,072 tokens of context and a q8_0 KV cache
(about 208KB per token at f16, roughly half that at q8_0), caps output at 32,768
tokens and disables context shifting, so out-of-budget requests are rejected
rather than silently truncated. Sampling follows the model card's agentic
setting: temperature 1.0, top-p 0.95, no top-k or min-p. Its chat template
emits XML tool calls (`<function=...>`), which llama-server parses. The template
keeps earlier turns' reasoning unless `preserve_thinking` is false, the
recommended mode for agent work. It has no MTP head and no vision input. llama-server drafts from n-grams already
in the context (`--spec-type ngram-mod`, stock lengths): output that repeats
the prompt, as edits and file rewrites do, decoded 9.6 instead of 7.0 tok/s,
and fresh text was unchanged (~6.7 tok/s). Shorter n-gram windows did no better.
A DFlash2 draft exists (ProCreations/Nanbeige4.3-33B-DFlash2) but only for
SGLang/exllamav3 on CUDA.
Context must fit input, history, tools, reasoning **and** the answer.

Measured on this M5 Pro (64GB) on 2026-11-21, with nothing else loaded:

| Prompt | Prefill | Decode |
|---|---|---|
| short | – | 8–8.5 tok/s |
| 18K tokens | ~140 tok/s (about 2 min) | ~7 tok/s |
| 62K tokens | ~78 tok/s (about 13 min) | ~4 tok/s |

Loading takes 6–40 s depending on the page cache. Thinking on/off, a tool
round trip and rejection of a 187K-token request (HTTP 400, no truncation) were
verified; free memory stayed at 14% or more at 62K. Larger micro-batches
(`-ub 2048`) did not speed up prefill. Use it for hard tasks where waiting pays
off, not for interactive back-and-forth; prompt caching makes later turns of
a session much faster than the first.

In Pi, open `/model` and select the provider/model; `/thinking` controls
reasoning. Nanbeige exposes only off and medium, where medium means thinking on.
OpenCode selects models through its model picker and relies on server defaults.
OpenCode's built-in `lmstudio` catalog is disabled so undownloaded models do not
appear.

## Install the weights

An explicit local operation, not part of normal apply. No weights belong in Git,
chezmoi externals or provisioning scripts. The pinned inventory is in
`home/.chezmoidata/local_models.json`.

The MTPLX pack:

```sh
mtplx pull Youssofal/Inkling-2-Mini-MTPLX-Optimized-Speed --cache-dir "$HOME/.mtplx/models"
```

The GGUF routes take their files, repo paths, sizes and SHA-256 from the
manifest. This resumes partial files and moves each into place only after its
byte count and hash match; a failed check leaves the partial for inspection.
Pass the route id: `qwen4-35b-a3b` (37,142,186,528 bytes) or `nanbeige43-33b`
(20,788,825,216):

```sh
python3 - qwen4-35b-a3b <<'PY'
import hashlib, json, os, subprocess, sys
src = subprocess.check_output(["chezmoi", "source-path"], text=True).strip()
m = next(x for x in json.load(open(src + "/.chezmoidata/local_models.json"))["localModels"]["additions"] if x["id"] == sys.argv[1])
d = os.path.expanduser("~/" + m["directory"]); os.makedirs(d, exist_ok=True)
base = "https://huggingface.co/%s/resolve/%s/" % (m["repo"], m["revision"])
for f in m["files"]:
    final = os.path.join(d, f["name"]); part = final + ".part"
    if os.path.exists(final): print("present", f["name"]); continue
    subprocess.run(["curl", "--fail", "--location", "--retry", "3", "--continue-at", "-", "--output", part, base + f.get("path", f["name"])], check=True)
    h = hashlib.sha256()
    with open(part, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 24), b""): h.update(chunk)
    if os.path.getsize(part) != f["size"] or h.hexdigest() != f["sha256"]: sys.exit("mismatch: " + part)
    os.rename(part, final); print("ok", f["name"])
PY
```

## Verify

After landing, with no inference request active:

```sh
chezmoi verify --exclude scripts ~/.config/llama-swap/config.yaml ~/.pi/agent/models.json ~/.pi/agent/settings.json ~/.config/opencode/opencode.jsonc
curl --fail --silent --show-error http://127.0.0.1:8000/v1/models
pi --list-models
```

Exercise a route with streaming, thinking on and off, and a tool round trip;
then a long prompt to check the context budget. Monitor memory and swap, check
that switching leaves only one model loaded, and finish by unloading it. A
working model catalog does not prove inference or the advertised context works.
