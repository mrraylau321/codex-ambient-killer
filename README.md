# codex-ambient-killer

**Stop the OpenAI Codex desktop app from quietly burning your token quota while
it sits idle.**

A small, dependency-free CLI that disables Codex's client-side **ambient mode** —
the auto-suggestion and background-refresh feature that fires model calls on its
own when the app is idle or on launch. If you have ever opened Codex, walked
away, and watched your usage tick up without typing a thing, this is one of the
levers you actually control.

```
$ python3 codex_ambient_killer.py status
Codex config directory: ~/.codex

config.toml: found
  [desktop] ambient-suggestions-enabled: true (ambient ON)

.codex-global-state.json: found
  ambient-suggestions-enabled: true (ambient ON)
  ambient-suggestions-background-refresh: true (ambient ON)

Codex desktop app: RUNNING (12 process(es))
  Note: the app rewrites .codex-global-state.json when it quits.

Summary: ambient mode is NOT fully disabled. Run `off` to disable it.
```

---

## What "ambient mode" is and why it burns tokens

The Codex desktop app can proactively generate suggestions for you. Two settings
drive that behavior:

- **Auto-suggestions** — the app sends a model request to propose next steps,
  including on app open.
- **Background refresh** — it periodically refreshes those suggestions on its
  own while the app is open, even when you are not interacting with it.

Each of those is a real model call against your account, so an idle (or merely
open) Codex window can keep spending quota in the background. For users on a
capped plan, this is a meaningful and **user-controllable** contributor to
"my quota drained way faster than I expected."

## What this tool does

`codex-ambient-killer` flips the two flags that control ambient mode, safely:

| File | Key(s) |
|------|--------|
| `~/.codex/config.toml` | `[desktop]` → `ambient-suggestions-enabled` |
| `~/.codex/.codex-global-state.json` | `ambient-suggestions-enabled`, `ambient-suggestions-background-refresh` |

It backs up each file before editing, preserves every other key, creates the
section/keys if they are missing, and handles the gotcha that the desktop app
rewrites its global-state file on quit (see *How it works*). It is fully
reversible with the `on` command.

## What this tool does **not** do

Be clear-eyed about scope:

- It changes only the **client-side** ambient feature. It does **not** and cannot
  alter OpenAI's **server-side** usage accounting, rate limiting, or any
  server-side anti-abuse flagging. If your usage is being over-counted or
  over-flagged on the server, this tool will not fix that — that is on OpenAI's
  side and outside any local config file.
- The `audit` command can show that ambient-related code **logged activity**
  (with timestamps) as circumstantial evidence. It **cannot** report token
  counts or quota percentages, because the local Codex log database does not
  store them. Do not read the audit output as an exact spend figure.

In short: this removes one concrete, controllable source of idle token burn. It
is not a cure-all for every quota complaint.

## Install

No dependencies. Python 3.11+ (uses the standard-library `tomllib`).

```bash
git clone https://github.com/mrraylau321/codex-ambient-killer.git
cd codex-ambient-killer
python3 codex_ambient_killer.py status
```

## Usage

```text
python3 codex_ambient_killer.py <command> [options]

Commands:
  status   Show current ambient flag states from both config files,
           and whether the Codex app is running.
  off      Disable ambient mode (sets the flags to false).
  on       Re-enable ambient mode (sets the flags to true).
  audit    Scan the Codex log database for ambient-related activity.

Common options:
  --codex-dir PATH   Codex config directory (default: $CODEX_HOME or ~/.codex)
  --dry-run          (off/on) Show what would change without writing.
  --kill             (off/on) Terminate the running Codex app first.
  --restart          (off/on) Relaunch the Codex app afterward (macOS).
```

### Disable ambient mode

Because the app rewrites its global-state file when it quits, the safe sequence
terminates Codex first, then edits, then relaunches:

```bash
python3 codex_ambient_killer.py off --kill --restart
```

Preview first if you prefer:

```bash
python3 codex_ambient_killer.py off --dry-run
```

Example output:

```text
About to disable Codex ambient mode in: ~/.codex

Applying changes:
  backed up config.toml -> config.toml.bak
  set [desktop] ambient-suggestions-enabled = false in config.toml
  backed up .codex-global-state.json -> .codex-global-state.json.bak
  set ambient-suggestions-enabled=false, ambient-suggestions-background-refresh=false in .codex-global-state.json

  Codex app terminated.
  Relaunched Codex.
```

### Re-enable

```bash
python3 codex_ambient_killer.py on --kill --restart
```

### Audit (evidence, not a spend total)

```bash
python3 codex_ambient_killer.py audit
```

Example output (synthetic):

```text
Scanning Codex logs for ambient-related activity: ~/.codex/logs_2.sqlite

HONEST NOTE: this database does not contain token counts or quota
percentages. ...

Matched 5 log row(s) mentioning 'ambient'.
Time range: 2026-06-20 09:14:02  ->  2026-06-27 21:40:55

By log level:
  INFO: 2
  DEBUG: 2
  TRACE: 1

Most recent 3 matching row(s):
  2026-06-27 21:40:55  [INFO]  codex_core::some_module
      ...
```

## How it works

1. **`config.toml`** is edited with a careful line edit (not a full re-serialize),
   so comments and every unrelated key are left untouched. The `[desktop]`
   section and key are created if absent.
2. **`.codex-global-state.json`** is parsed, the two ambient keys are set, and it
   is written back — all other keys preserved. If the file is not valid JSON the
   tool refuses to edit it rather than risk corrupting it.
3. **The quit-before-edit gotcha:** the Codex desktop app rewrites
   `.codex-global-state.json` when it quits. If you edit that file while the app
   is running, your change is overwritten on the next quit. So `off`/`on` detect
   a running app and refuse to proceed unless you pass `--kill` (or quit Codex
   yourself). `--restart` relaunches it once the edit is done.
4. **Backups:** every file touched is copied to `*.bak` first.

## Caveats

- **Codex-version dependent.** These config keys were verified on the macOS Codex
  desktop build. Future versions may rename or relocate them; if `status` reports
  a key as "not set", that may be why. The tool fails safe (it will create the
  documented keys, but cannot honor keys it does not know about).
- **Desktop-app specifics are macOS-verified.** The default paths (`~/.codex`)
  and read logic work on Linux too, but the app-quit/relaunch helpers
  (`osascript`, `open -a Codex`) are macOS-oriented. On other platforms, quit and
  relaunch Codex manually.
- **The audit cannot read your quota.** It is circumstantial log evidence only;
  there is no token-count table in the local database.

## License

MIT — see [LICENSE](LICENSE).
