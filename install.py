#!/usr/bin/env python3
"""Install Tanukura into Code Puppy and the other MCP harnesses.

    python install.py                     # every detected harness
    python install.py code-puppy          # just Code Puppy
    python install.py --project .         # project-scoped Code Puppy plugin
    python install.py --status            # audit what is installed, install nothing
    python install.py --suite ../tanukura-bento-suite

Undo it with `python uninstall.py` from this same folder. That script is standard
library only and needs neither this one nor the Bento suite to work.

The actual installation lives in `tanukura-bento-suite` (`bento install`), which is the
one place that knows where each harness keeps its config. This script finds that
checkout, runs it, and reports back.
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
INSTALLER = ROOT / "src" / "tanukura_tui" / "install_suite.py"


def _utf8_console() -> None:
    """A cp1252 console cannot print 狸 or the harness table; make it UTF-8."""
    for stream in (sys.stdout, sys.stderr):
        with contextlib.suppress(AttributeError, OSError, ValueError):
            stream.reconfigure(encoding="utf-8", errors="replace")  # type: ignore[union-attr]


def _load_installer() -> Any:
    """Import `install_suite.py` by path so this runs with any Python 3.11+, venv or not."""
    spec = importlib.util.spec_from_file_location("tanukura_install_suite", INSTALLER)
    if spec is None or spec.loader is None:
        raise SystemExit(f"cannot load {INSTALLER}")
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module  # `dataclasses` looks the module up by name
    spec.loader.exec_module(module)
    return module


def main(argv: list[str] | None = None) -> int:
    _utf8_console()
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("harnesses", nargs="*", help="harness ids to install into (default: auto)")
    parser.add_argument(
        "--project", action="append", default=[], metavar="DIR", help="project-scoped Code Puppy plugin"
    )
    parser.add_argument("--suite", metavar="DIR", help="path to the tanukura-bento-suite checkout")
    parser.add_argument("--status", action="store_true", help="report what is installed instead of installing")
    parser.add_argument("--dry-run", action="store_true", help="print the command without running it")
    parser.add_argument("--json", action="store_true", help="emit the raw result as JSON")
    args = parser.parse_args(argv)

    result = _load_installer().install(
        targets=args.harnesses,
        projects=args.project,
        suite=args.suite,
        status=args.status,
        dry_run=args.dry_run,
    )

    if args.json:
        print(json.dumps(result, indent=2))
        return 0 if result["ok"] else 1

    if result.get("error"):
        print(f"狸 install failed: {result['error']}", file=sys.stderr)
        return 1

    for entry in result["results"]:
        print("$ " + " ".join(entry["command"]))
        if entry.get("stdout"):
            print(entry["stdout"].rstrip())
        if entry.get("stderr"):
            print(entry["stderr"].rstrip(), file=sys.stderr)

    if not result["ok"]:
        print("\n狸 install failed — see the output above.", file=sys.stderr)
        return 1
    print(f"\n狸 installed via {result['suite']}. Undo with `python uninstall.py` in this folder.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
