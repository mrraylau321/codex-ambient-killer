#!/usr/bin/env python3
"""codex-ambient-killer: disable OpenAI Codex desktop "ambient" mode to stop idle token burn.

Ambient mode is a client-side feature of the Codex desktop app that fires model
calls on its own (auto-suggestions plus a background refresh) when the app is
idle or on launch. That activity consumes your token/usage quota without you
typing anything. This tool flips the two flags that control it, safely.

It edits two files under the Codex config directory (default: ~/.codex):

  * config.toml                  -> [desktop] ambient-suggestions-enabled
  * .codex-global-state.json     -> ambient-suggestions-enabled
                                    ambient-suggestions-background-refresh

The desktop app rewrites .codex-global-state.json when it quits, so this tool
warns (and can optionally kill) the running app before editing, then offers to
relaunch it.

Dependency-free: Python 3.11+ standard library only.

NOTE ON SCOPE: This disables the *client-side* ambient feature only. It does
NOT and cannot change OpenAI's server-side usage accounting or any server-side
anti-abuse flagging. See README.md.
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import signal
import sqlite3
import subprocess
import sys
import time
from pathlib import Path

try:
    import tomllib  # Python 3.11+
except ModuleNotFoundError:  # pragma: no cover - guarded for old interpreters
    tomllib = None

CONFIG_TOML = "config.toml"
GLOBAL_STATE = ".codex-global-state.json"
LOGS_DB = "logs_2.sqlite"

TOML_KEY = "ambient-suggestions-enabled"
JSON_KEYS = ("ambient-suggestions-enabled", "ambient-suggestions-background-refresh")

DESKTOP_SECTION = "desktop"


# --------------------------------------------------------------------------- #
# Small helpers
# --------------------------------------------------------------------------- #

def default_codex_dir() -> Path:
    return Path(os.environ.get("CODEX_HOME", Path.home() / ".codex"))


def backup_file(path: Path, dry_run: bool) -> Path | None:
    """Copy path -> path.bak before editing. Returns the backup path."""
    if not path.exists():
        return None
    bak = path.with_suffix(path.suffix + ".bak")
    if dry_run:
        print(f"  [dry-run] would back up {path.name} -> {bak.name}")
        return bak
    shutil.copy2(path, bak)
    print(f"  backed up {path.name} -> {bak.name}")
    return bak


def codex_running() -> list[int]:
    """Return PIDs of the running Codex desktop app (macOS/Linux best-effort)."""
    try:
        out = subprocess.run(
            ["pgrep", "-f", "Codex"],
            capture_output=True,
            text=True,
            check=False,
        )
    except FileNotFoundError:
        return []
    pids: list[int] = []
    for line in out.stdout.splitlines():
        line = line.strip()
        if line.isdigit():
            pids.append(int(line))
    # Exclude our own process just in case the script path matches.
    return [p for p in pids if p != os.getpid()]


def kill_codex(pids: list[int], dry_run: bool) -> None:
    if dry_run:
        print(f"  [dry-run] would terminate Codex pids: {pids}")
        return
    # Prefer a graceful app quit on macOS; fall back to signals.
    if sys.platform == "darwin":
        subprocess.run(
            ["osascript", "-e", 'tell application "Codex" to quit'],
            capture_output=True,
            check=False,
        )
        time.sleep(1.5)
    for pid in codex_running():
        try:
            os.kill(pid, signal.SIGTERM)
        except ProcessLookupError:
            pass
    time.sleep(1.0)
    survivors = codex_running()
    if survivors:
        for pid in survivors:
            try:
                os.kill(pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
    print("  Codex app terminated.")


def relaunch_codex(dry_run: bool) -> None:
    if dry_run:
        print("  [dry-run] would relaunch Codex")
        return
    if sys.platform == "darwin":
        subprocess.run(["open", "-a", "Codex"], capture_output=True, check=False)
        print("  Relaunched Codex.")
    else:
        print("  Please relaunch the Codex app manually on this platform.")


# --------------------------------------------------------------------------- #
# config.toml handling (line-edit; preserves all other keys/comments)
# --------------------------------------------------------------------------- #

def read_toml_flag(path: Path) -> bool | None:
    """Return the [desktop] ambient flag, or None if file/section/key missing."""
    if not path.exists() or tomllib is None:
        return None
    try:
        with path.open("rb") as fh:
            data = tomllib.load(fh)
    except (OSError, tomllib.TOMLDecodeError):
        return None
    section = data.get(DESKTOP_SECTION)
    if not isinstance(section, dict) or TOML_KEY not in section:
        return None
    val = section[TOML_KEY]
    return bool(val) if isinstance(val, bool) else None


def set_toml_flag(path: Path, value: bool, dry_run: bool) -> None:
    """Set [desktop] ambient-suggestions-enabled without disturbing other keys.

    Strategy: a careful line edit. We only touch the target key inside the
    [desktop] table; if the section or key is absent we append/insert it.
    """
    literal = "true" if value else "false"
    desired_line = f"{TOML_KEY} = {literal}"

    if not path.exists():
        if dry_run:
            print(f"  [dry-run] would create {path.name} with [{DESKTOP_SECTION}] "
                  f"{desired_line}")
            return
        path.write_text(f"[{DESKTOP_SECTION}]\n{desired_line}\n", encoding="utf-8")
        print(f"  created {path.name} with [{DESKTOP_SECTION}] {desired_line}")
        return

    lines = path.read_text(encoding="utf-8").splitlines()
    out: list[str] = []
    in_desktop = False
    key_set = False
    desktop_seen = False

    def is_section_header(s: str) -> bool:
        t = s.strip()
        return t.startswith("[") and t.endswith("]")

    for line in lines:
        stripped = line.strip()
        if is_section_header(line):
            # Leaving a section: if we were in [desktop] and never set the key,
            # inject it just before this new header.
            if in_desktop and not key_set:
                out.append(desired_line)
                key_set = True
            in_desktop = stripped == f"[{DESKTOP_SECTION}]"
            if in_desktop:
                desktop_seen = True
            out.append(line)
            continue

        if in_desktop and stripped.split("=")[0].strip() == TOML_KEY:
            out.append(desired_line)
            key_set = True
            continue

        out.append(line)

    # End of file: still inside [desktop] without having set the key.
    if in_desktop and not key_set:
        out.append(desired_line)
        key_set = True

    # No [desktop] section existed at all -> append a fresh one.
    if not desktop_seen:
        if out and out[-1].strip() != "":
            out.append("")
        out.append(f"[{DESKTOP_SECTION}]")
        out.append(desired_line)
        key_set = True

    new_text = "\n".join(out) + "\n"
    if dry_run:
        print(f"  [dry-run] would set [{DESKTOP_SECTION}] {desired_line} in "
              f"{path.name}")
        return
    path.write_text(new_text, encoding="utf-8")
    print(f"  set [{DESKTOP_SECTION}] {desired_line} in {path.name}")


# --------------------------------------------------------------------------- #
# .codex-global-state.json handling
# --------------------------------------------------------------------------- #

def read_json_flags(path: Path) -> dict[str, bool | None]:
    result: dict[str, bool | None] = {k: None for k in JSON_KEYS}
    if not path.exists():
        return result
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return result
    if not isinstance(data, dict):
        return result
    for k in JSON_KEYS:
        if k in data and isinstance(data[k], bool):
            result[k] = data[k]
    return result


def set_json_flags(path: Path, value: bool, dry_run: bool) -> None:
    """Set both ambient keys in the global-state JSON, preserving every other key."""
    if path.exists():
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            print(f"  WARNING: {path.name} is not valid JSON; refusing to edit it.")
            return
        if not isinstance(data, dict):
            print(f"  WARNING: {path.name} is not a JSON object; refusing to edit.")
            return
    else:
        data = {}

    for k in JSON_KEYS:
        data[k] = value

    if dry_run:
        flags = ", ".join(f"{k}={str(value).lower()}" for k in JSON_KEYS)
        print(f"  [dry-run] would set {flags} in {path.name}")
        return

    # Pretty-print with a trailing newline; the app re-serializes its own way
    # on next quit, which is fine.
    path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    flags = ", ".join(f"{k}={str(value).lower()}" for k in JSON_KEYS)
    print(f"  set {flags} in {path.name}")


# --------------------------------------------------------------------------- #
# Subcommands
# --------------------------------------------------------------------------- #

def fmt_flag(value: bool | None) -> str:
    if value is None:
        return "not set"
    return "true (ambient ON)" if value else "false (ambient OFF)"


def cmd_status(args: argparse.Namespace) -> int:
    codex_dir = Path(args.codex_dir).expanduser()
    toml_path = codex_dir / CONFIG_TOML
    json_path = codex_dir / GLOBAL_STATE

    print(f"Codex config directory: {codex_dir}")
    print()

    print(f"{CONFIG_TOML}: {'found' if toml_path.exists() else 'MISSING'}")
    toml_flag = read_toml_flag(toml_path)
    print(f"  [{DESKTOP_SECTION}] {TOML_KEY}: {fmt_flag(toml_flag)}")
    print()

    print(f"{GLOBAL_STATE}: {'found' if json_path.exists() else 'MISSING'}")
    json_flags = read_json_flags(json_path)
    for k in JSON_KEYS:
        print(f"  {k}: {fmt_flag(json_flags[k])}")
    print()

    pids = codex_running()
    if pids:
        print(f"Codex desktop app: RUNNING ({len(pids)} process(es))")
        print("  Note: the app rewrites .codex-global-state.json when it quits.")
    else:
        print("Codex desktop app: not running")
    print()

    all_off = (
        toml_flag is False
        and json_flags[JSON_KEYS[0]] is False
        and json_flags[JSON_KEYS[1]] is False
    )
    if all_off:
        print("Summary: ambient mode is fully DISABLED.")
    else:
        print("Summary: ambient mode is NOT fully disabled. Run `off` to disable it.")
    return 0


def cmd_set(args: argparse.Namespace, value: bool) -> int:
    codex_dir = Path(args.codex_dir).expanduser()
    toml_path = codex_dir / CONFIG_TOML
    json_path = codex_dir / GLOBAL_STATE
    action = "enable" if value else "disable"

    if not codex_dir.exists():
        print(f"Codex config directory not found: {codex_dir}")
        print("Is the Codex desktop app installed? Use --codex-dir to override.")
        return 1

    print(f"About to {action} Codex ambient mode in: {codex_dir}")
    if args.dry_run:
        print("(dry-run: no files will be changed)\n")

    pids = codex_running()
    if pids:
        print(f"\nCodex desktop app is RUNNING ({len(pids)} process(es)).")
        print("It rewrites .codex-global-state.json on quit, which would undo a")
        print("JSON edit made while it is running.")
        if args.kill:
            print("Terminating Codex before editing (--kill)...")
            kill_codex(pids, args.dry_run)
        else:
            print("Re-run with --kill to terminate it automatically, or quit Codex")
            print("yourself, before applying changes. Aborting to stay safe.")
            if not args.dry_run:
                return 2
            print("(dry-run: continuing to show planned changes)")

    print("\nApplying changes:")
    backup_file(toml_path, args.dry_run)
    set_toml_flag(toml_path, value, args.dry_run)
    backup_file(json_path, args.dry_run)
    set_json_flags(json_path, value, args.dry_run)

    print()
    if args.dry_run:
        print("Dry-run complete. No files were modified.")
        return 0

    if args.restart:
        relaunch_codex(args.dry_run)
    else:
        print("Done. Relaunch the Codex app for the change to take effect")
        print("(or re-run with --restart to relaunch it now).")
    return 0


def cmd_off(args: argparse.Namespace) -> int:
    return cmd_set(args, value=False)


def cmd_on(args: argparse.Namespace) -> int:
    return cmd_set(args, value=True)


def cmd_audit(args: argparse.Namespace) -> int:
    codex_dir = Path(args.codex_dir).expanduser()
    db_path = codex_dir / LOGS_DB

    print(f"Scanning Codex logs for ambient-related activity: {db_path}")
    print()
    print("HONEST NOTE: this database does not contain token counts or quota")
    print("percentages. It can show that ambient-related code logged activity")
    print("(with timestamps) as circumstantial evidence of background firing,")
    print("but it cannot report exactly how much quota was consumed.")
    print()

    if not db_path.exists():
        print("Log database not found. Nothing to audit.")
        return 1

    # Open read-only so we never disturb the live app's database.
    try:
        conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
    except sqlite3.Error as exc:
        print(f"Could not open log database read-only: {exc}")
        return 1

    try:
        cur = conn.cursor()
        like = "%ambient%"
        # Match any of the descriptive text columns.
        query = (
            "SELECT ts, level, target, module_path, feedback_log_body "
            "FROM logs "
            "WHERE target LIKE ? OR module_path LIKE ? OR feedback_log_body LIKE ? "
            "ORDER BY ts DESC"
        )
        try:
            rows = cur.execute(query, (like, like, like)).fetchall()
        except sqlite3.Error as exc:
            print(f"Query failed (schema may have changed): {exc}")
            return 1

        total = len(rows)
        print(f"Matched {total} log row(s) mentioning 'ambient'.")
        if total == 0:
            print("No ambient-related log activity found.")
            return 0

        newest = rows[0][0]
        oldest = rows[-1][0]

        def fmt_ts(ts: object) -> str:
            try:
                return time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(float(ts)))
            except (TypeError, ValueError):
                return str(ts)

        print(f"Time range: {fmt_ts(oldest)}  ->  {fmt_ts(newest)}")
        print()

        # Breakdown by level.
        by_level: dict[str, int] = {}
        for ts, level, *_ in rows:
            by_level[level or "?"] = by_level.get(level or "?", 0) + 1
        print("By log level:")
        for lvl, n in sorted(by_level.items(), key=lambda kv: -kv[1]):
            print(f"  {lvl}: {n}")
        print()

        n = max(0, args.limit)
        print(f"Most recent {min(n, total)} matching row(s):")
        for ts, level, target, module_path, body in rows[:n]:
            where = target or module_path or "?"
            text = (body or "").replace("\n", " ").strip()
            if len(text) > 100:
                text = text[:97] + "..."
            print(f"  {fmt_ts(ts)}  [{level}]  {where}")
            if text:
                print(f"      {text}")
    finally:
        conn.close()
    return 0


# --------------------------------------------------------------------------- #
# Argument parsing
# --------------------------------------------------------------------------- #

def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="codex_ambient_killer.py",
        description="Disable OpenAI Codex desktop 'ambient' mode to stop idle "
                    "token burn.",
    )
    parser.add_argument(
        "--codex-dir",
        default=str(default_codex_dir()),
        help="Codex config directory (default: $CODEX_HOME or ~/.codex).",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p_status = sub.add_parser("status", help="Show current ambient flag states.")
    p_status.set_defaults(func=cmd_status)

    def add_set_args(p: argparse.ArgumentParser) -> None:
        p.add_argument("--dry-run", action="store_true",
                       help="Show what would change without writing files.")
        p.add_argument("--kill", action="store_true",
                       help="Terminate the Codex app first if it is running.")
        p.add_argument("--restart", action="store_true",
                       help="Relaunch the Codex app after applying changes (macOS).")

    p_off = sub.add_parser("off", help="Disable ambient mode (sets flags false).")
    add_set_args(p_off)
    p_off.set_defaults(func=cmd_off)

    p_on = sub.add_parser("on", help="Re-enable ambient mode (sets flags true).")
    add_set_args(p_on)
    p_on.set_defaults(func=cmd_on)

    p_audit = sub.add_parser(
        "audit", help="Scan logs for ambient-related activity (no token counts).")
    p_audit.add_argument("--limit", type=int, default=10,
                         help="Number of recent matching rows to print (default: 10).")
    p_audit.set_defaults(func=cmd_audit)

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if tomllib is None and args.command in {"status", "off", "on"}:
        print("This tool requires Python 3.11+ (the 'tomllib' module).",
              file=sys.stderr)
        return 1
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
