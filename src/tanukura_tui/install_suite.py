"""Install the Tanukura stack by delegating to the sibling `tanukura-bento-suite`.

There is exactly one installer that knows where each harness keeps its config, the plugin
directory and the shims: `bento install`. This module finds that checkout, runs it, and
hands back what it said. It stays deliberately thin — a second installer would be a second
thing to keep in sync, and a second thing to get wrong.

Removal is the other half and lives in `teardown.py`: standard library only, and it never
imports this module or the package, so it still works when an install is broken.
"""

from __future__ import annotations

import os
import shutil
import subprocess
from collections.abc import Sequence
from pathlib import Path
from typing import Any

__all__ = ["bento_suite_root", "install"]


# ---------------------------------------------------------------------------
# Install (delegated)
# ---------------------------------------------------------------------------


def bento_suite_root(explicit: str | Path | None = None) -> Path | None:
    """Find the sibling `tanukura-bento-suite` checkout that owns the real installer."""
    for candidate in (explicit, os.environ.get("TANUKURA_BENTO_SUITE")):
        if candidate:
            path = Path(candidate).expanduser().resolve()
            if (path / "src" / "tanukura_bento").is_dir():
                return path
    repo = Path(__file__).resolve().parents[2]
    for name in ("tanukura-bento-suite", "tanukura-bento"):
        path = (repo.parent / name).resolve()
        if (path / "src" / "tanukura_bento").is_dir():
            return path
    return None


def _bento_command(suite: Path) -> list[str]:
    """Prefer the suite's own venv entry point, then `uv run --directory`."""
    for exe in (suite / ".venv" / "Scripts" / "bento.exe", suite / ".venv" / "bin" / "bento"):
        if exe.exists():
            return [str(exe)]
    uv = shutil.which("uv")
    if uv:
        return [uv, "run", "--directory", str(suite), "bento"]
    return []


def install(
    *,
    targets: Sequence[str] = (),
    projects: Sequence[str | Path] = (),
    suite: str | Path | None = None,
    status: bool = False,
    dry_run: bool = False,
) -> dict[str, Any]:
    """Install the stack by delegating to `bento`, the one installer that knows how."""
    root = bento_suite_root(suite)
    if root is None:
        return {
            "ok": False,
            "error": (
                "tanukura-bento-suite not found: pass --suite <path> or set TANUKURA_BENTO_SUITE "
                "to the checkout holding src/tanukura_bento"
            ),
            "results": [],
        }
    base = _bento_command(root)
    if not base:
        return {
            "ok": False,
            "error": f"no `bento` entry point in {root}: run `uv sync` there first",
            "results": [],
        }

    resolved = [str(Path(project).expanduser().resolve()) for project in projects]
    commands: list[list[str]] = []
    if status:
        for project in resolved or [None]:
            commands.append([*base, "install", "--status", *(["--project", project] if project else [])])
    elif resolved:
        commands.extend([*base, "install-puppy", "--project", project] for project in resolved)
    else:
        commands.append([*base, "install", *(targets or ["auto"])])

    results: list[dict[str, Any]] = []
    for command in commands:
        if dry_run:
            results.append({"command": command, "returncode": None})
            continue
        try:
            done = subprocess.run(
                command,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                check=False,
                timeout=600,
            )
        except (OSError, subprocess.SubprocessError) as exc:
            results.append({"command": command, "returncode": 1, "stderr": str(exc)})
            continue
        results.append(
            {
                "command": command,
                "returncode": done.returncode,
                "stdout": done.stdout,
                "stderr": done.stderr,
            }
        )
    return {
        "ok": all(entry["returncode"] == 0 for entry in results if entry["returncode"] is not None),
        "suite": str(root),
        "results": results,
    }
