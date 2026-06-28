---
name: codex-ambient-killer
description: Disable OpenAI Codex desktop "ambient" mode to stop idle token burn. Use when the user reports Codex draining quota while idle, asks to turn off Codex auto-suggestions / background refresh, or wants to check/audit ambient-mode activity. Wraps the dependency-free codex_ambient_killer.py CLI (status / off / on / audit).
---

# codex-ambient-killer

Disable the Codex desktop app's client-side **ambient mode** — the
auto-suggestion plus background-refresh feature that fires model calls on its
own (when idle or on launch) and consumes token/usage quota without the user
typing anything.

The tool edits two files under the Codex config dir (default `~/.codex`):
`config.toml` (`[desktop] ambient-suggestions-enabled`) and
`.codex-global-state.json` (`ambient-suggestions-enabled` and
`ambient-suggestions-background-refresh`).

## How to use

The CLI is `codex_ambient_killer.py` (Python 3.11+, standard library only).

1. **Check current state first:**
   ```
   python3 codex_ambient_killer.py status
   ```

2. **Disable ambient mode.** The desktop app rewrites the global-state file when
   it quits, so it must be terminated before the JSON edit. Pass `--kill` to do
   that automatically and `--restart` to relaunch it afterward (macOS):
   ```
   python3 codex_ambient_killer.py off --kill --restart
   ```
   Each edited file is backed up to `*.bak` first; other keys are preserved.

3. **Preview without writing** (recommended before the real run):
   ```
   python3 codex_ambient_killer.py off --dry-run
   ```

4. **Re-enable** (reversible):
   ```
   python3 codex_ambient_killer.py on --kill --restart
   ```

5. **Audit** ambient-related log activity as circumstantial evidence:
   ```
   python3 codex_ambient_killer.py audit
   ```

Use `--codex-dir PATH` to point at a non-default config directory.

## Honesty notes (relay these, do not overclaim)

- This disables only the **client-side** ambient feature. It does **not** change
  OpenAI's server-side usage accounting or any server-side rate/abuse handling.
- The `audit` command can show that ambient-related code logged activity (with
  timestamps), but the local log database holds **no token counts or quota
  percentages**, so it cannot report exactly how much quota was consumed.
- The exact config keys are Codex-version dependent and were verified on the
  macOS desktop build. If `status` shows keys as "not set", the build may have
  renamed them — report that rather than forcing a change.
