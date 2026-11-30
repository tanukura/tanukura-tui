#!/usr/bin/env python3
"""Remove everything Tanukura installed, so Code Puppy is vanilla again.

    python uninstall.py                   # remove it all
    python uninstall.py --dry-run         # show what would go, touch nothing
    python uninstall.py --project .       # also a project-scoped plugin in ./.code_puppy
    python uninstall.py --keep-settings   # keep the loadout and settings, both copies
    python uninstall.py --purge           # also delete Bento's runtime state (hub, receipts)

This script is deliberately boring: standard library only, and it loads
`src/tanukura_tui/teardown.py` by path instead of importing the package. No venv, no
`uv sync`, no installed Tanukura. That is the whole point — when the takeover broke,
this is the way out, so it must not depend on anything it is removing.

It removes the Code Puppy plugin directory (user and project scope), the `config.db`
records, the SHA-256 approvals, the MCP server entry in every harness, the skill and
slash-command files, every shim Bento recorded in its `installation.json`, the
`pup` → `tanukura-pup` alias block from every PowerShell profile that got one (handing
`pup` back to whatever you had), and the loadout and settings unless `--keep-settings`.
Anything it cannot delete is reported, and the rest still runs.
"""

from __future__ import annotations

import argparse
import contextlib
import importlib.util
import json
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent
TEARDOWN = ROOT / "src" / "tanukura_tui" / "teardown.py"


def _utf8_console() -> None:
    """A cp1252 console cannot print a non-ASCII path; make it UTF-8."""
    for stream in (sys.stdout, sys.stderr):
        with contextlib.suppress(AttributeError, OSError, ValueError):
            stream.reconfigure(encoding="utf-8", errors="replace")  # type: ignore[union-attr]


def _load_teardown() -> Any:
    """Import `teardown.py` by path, skipping `tanukura_tui/__init__.py` and everything it imports."""
    spec = importlib.util.spec_from_file_location("tanukura_teardown", TEARDOWN)
    if spec is None or spec.loader is None:
        raise SystemExit(f"cannot load {TEARDOWN}")
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module  # `dataclasses` looks the module up by name
    spec.loader.exec_module(module)
    return module


def main(argv: list[str] | None = None) -> int:
    _utf8_console()
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument(
        "--project", action="append", default=[], metavar="DIR", help="project root holding .code_puppy/plugins"
    )
    parser.add_argument("--keep-settings", action="store_true", help="keep Code Puppy's and Bento's settings")
    parser.add_argument(
        "--purge", action="store_true", help="also delete Bento's runtime state (hub, receipts, telemetry)"
    )
    parser.add_argument("--dry-run", action="store_true", help="list what would be removed and stop")
    parser.add_argument("--json", action="store_true", help="emit the report as JSON")
    args = parser.parse_args(argv)

    result = _load_teardown().uninstall(
        projects=args.project,
        keep_settings=args.keep_settings,
        purge=args.purge,
        dry_run=args.dry_run,
    )

    if args.json:
        print(json.dumps(result, indent=2))
        return 0 if result["ok"] else 1

    verb = "would remove" if result["dry_run"] else "removed"
    for action in result["actions"]:
        print(f"  {verb:<13} {action['kind']:<12} {action['target']}")
    for kept in result["kept"]:
        print(f"  {'kept':<13} {kept}")
    for error in result["errors"]:
        print(f"  {'failed':<13} {error}", file=sys.stderr)

    if not result["actions"] and not result["errors"]:
        print("nothing to remove — Tanukura is not installed here.")
        return 0

    print()
    if result["dry_run"]:
        print(f"{len(result['actions'])} item(s) would be removed. Re-run without --dry-run to do it.")
    else:
        print(f"{len(result['actions'])} item(s) removed. Restart Code Puppy to pick it up.")
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
