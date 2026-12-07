"""Fetch, install and uninstall tanukura-tensor, the optional model-routing add-on.

    python -m tanukura_tui.tensor_addon install      # newest tag, else the default branch
    python -m tanukura_tui.tensor_addon install --ref v0.2.0
    python -m tanukura_tui.tensor_addon status
    python -m tanukura_tui.tensor_addon uninstall    # its own uninstall, then the clone
    python -m tanukura_tui.tensor_addon ensure       # start its two local services, hidden

tanukura-tensor installs itself (its `install.py`) and backs itself out (its `uninstall.py`);
this module only clones it, picks the version, runs those two scripts, and (through
`ensure_services`) starts the services Code Puppy talks to. Standard library and the git CLI
only, so it works before anything else is installed.

The clone lives in %LOCALAPPDATA%\\Tanukura\\tanukura-tensor (~/.local/share/Tanukura/... off
Windows; `--dir` or $TANUKURA_TENSOR_DIR to move it). A note in the clone's .git folder says
whether this module made the clone, so uninstall removes only a clone it created.
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import stat
import subprocess
import sys
import tomllib
from collections.abc import Callable
from pathlib import Path

REPO = "https://github.com/tanukura/tanukura-tensor.git"
_NOTE = "tanukura-tui-addon.json"  # inside .git: never shows up as a change in the clone
_HIDDEN = getattr(subprocess, "CREATE_NO_WINDOW", 0)


def _sibling_workspace_dir() -> Path | None:
    """Find a sibling `tanukura-tensor` checkout (e.g. monorepo/workspace layout) with a venv."""
    here = Path(__file__).resolve()
    for parent in here.parents:
        cand = parent / "tanukura-tensor"
        if (cand / ".git").exists() and venv_python(cand) is not None:
            return cand
    return None


def default_dir() -> Path:
    if env := os.environ.get("TANUKURA_TENSOR_DIR"):
        return Path(env)
    base = os.environ.get("LOCALAPPDATA") or str(Path.home() / ".local" / "share")
    standard = Path(base) / "Tanukura" / "tanukura-tensor"
    if (standard / ".git").exists() or venv_python(standard) is not None:
        return standard
    sibling = _sibling_workspace_dir()
    if sibling is not None:
        return sibling
    return standard


def _git(*args: str, cwd: Path | None = None) -> str:
    out = subprocess.run(
        ["git", *args],
        cwd=cwd,
        check=True,
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    return out.stdout.strip()


def _note(dest: Path) -> dict:
    p = dest / ".git" / _NOTE
    return json.loads(p.read_text(encoding="utf-8")) if p.exists() else {}


def newest_ref(dest: Path) -> str:
    """The highest version tag, or the remote's default branch when the repo has no tags."""
    tags = _git("tag", "--list", "--sort=-v:refname", cwd=dest).splitlines()
    return tags[0] if tags else "origin/HEAD"


def install(dest: Path | None = None, *, repo: str = REPO, ref: str | None = None,
            python: str = sys.executable, run: Callable[..., object] = subprocess.run) -> dict:
    """Clone or update, check out `ref` (default: newest tag), run the add-on's install.py."""
    dest = dest or default_dir()
    created = not (dest / ".git").exists()
    if created:
        dest.parent.mkdir(parents=True, exist_ok=True)
        _git("clone", "--quiet", repo, str(dest))
    else:
        _git("fetch", "--quiet", "--tags", "--force", "origin", cwd=dest)
        _git("remote", "set-head", "origin", "--auto", cwd=dest)
    target = ref or newest_ref(dest)
    _git("checkout", "--quiet", "--detach", target, cwd=dest)
    note = {"cloned": _note(dest).get("cloned", created), "ref": target, "repo": repo}
    (dest / ".git" / _NOTE).write_text(json.dumps(note), encoding="utf-8")
    run([python, str(dest / "install.py")], cwd=dest, check=True)
    return {"installed": True, "dir": str(dest), **note}


def uninstall(dest: Path | None = None, *, keep_clone: bool = False, python: str = sys.executable,
              run: Callable[..., object] = subprocess.run) -> dict:
    """Run the add-on's uninstall.py, then remove the clone if this module made it. Idempotent."""
    dest = dest or default_dir()
    if not (dest / ".git").exists():
        return {"removed": False, "dir": str(dest), "reason": "not installed"}
    if (dest / "uninstall.py").exists():
        run([python, str(dest / "uninstall.py")], cwd=dest, check=True)
    cloned = _note(dest).get("cloned", False)
    if cloned and not keep_clone:
        def unlock(fn, path, _exc):  # git marks its objects read-only on Windows
            os.chmod(path, stat.S_IWRITE)
            fn(path)
        shutil.rmtree(dest, onerror=unlock)
    return {"removed": True, "dir": str(dest), "clone_removed": bool(cloned and not keep_clone)}


def status(dest: Path | None = None) -> dict:
    dest = dest or default_dir()
    if not (dest / ".git").exists():
        return {"installed": False, "dir": str(dest)}
    return {"installed": True, "dir": str(dest), "version": _git("describe", "--tags", "--always", cwd=dest), **_note(dest)}


def venv_python(dest: Path | None = None) -> Path | None:
    """The add-on's own interpreter, or None until its `install.py` has made the venv."""
    dest = dest or default_dir()
    for parts in ((".venv", "Scripts", "python.exe"), (".venv", "bin", "python")):
        py = dest.joinpath(*parts)
        if py.is_file():
            return py
    return None


def autostart_with_tui(dest: Path | None = None) -> bool:
    """`[tensor].autostart_with_tui` from the clone's tensor.toml; true when unset or unreadable."""
    dest = dest or default_dir()
    for name in ("tensor.toml", "tensor.example.toml"):
        cfg = dest / name
        if not cfg.is_file():
            continue
        try:
            return bool(tomllib.loads(cfg.read_text(encoding="utf-8")).get("tensor", {}).get("autostart_with_tui", True))
        except (OSError, ValueError):
            return True
    return True


def ensure_services(dest: Path | None = None, *, timeout: float = 10.0, python: Path | None = None,
                    run: Callable[..., object] = subprocess.run) -> dict:
    """Start the add-on's two local services, hidden and idempotent; the add-on's JSON back.

    Nothing is started when the add-on is not installed (`{"installed": False}`) or when
    `[tensor].autostart_with_tui` is false (`{"installed": True, "autostart": False}`). The
    services themselves health-check first, so calling this twice starts nothing twice.
    """
    dest = dest or default_dir()
    if not (dest / ".git").exists():
        return {"installed": False, "dir": str(dest)}
    py = python or venv_python(dest)
    if py is None:
        return {"installed": False, "dir": str(dest), "reason": "the add-on's venv is missing; run its install.py"}
    if not autostart_with_tui(dest):
        return {"installed": True, "autostart": False, "dir": str(dest)}
    try:
        out = run([str(py), "-m", "tanukura_tensor.cli", "services", "ensure"], cwd=dest,
                  stdin=subprocess.DEVNULL, capture_output=True, text=True,
                  encoding="utf-8", errors="replace", timeout=timeout + 60, creationflags=_HIDDEN,
                  env=os.environ | {"PYTHONUTF8": "1"})
    except (OSError, subprocess.SubprocessError) as exc:
        return {"installed": True, "dir": str(dest), "error": f"could not start the services: {exc}"}
    try:
        services = json.loads(getattr(out, "stdout", "") or "{}")
    except ValueError:
        services = {}
    if not services:
        detail = (getattr(out, "stderr", "") or getattr(out, "stdout", "") or "").strip()[-400:]
        return {"installed": True, "dir": str(dest), "error": detail or "the add-on printed no services"}
    return {"installed": True, "autostart": True, "dir": str(dest), "services": services}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="tanukura-tensor-addon", description=__doc__.split("\n\n")[0])
    ap.add_argument("verb", choices=["install", "uninstall", "status", "ensure"])
    ap.add_argument("--dir", type=Path, help="where the clone lives (default: %%LOCALAPPDATA%%/Tanukura/tanukura-tensor)")
    ap.add_argument("--repo", default=os.environ.get("TANUKURA_TENSOR_REPO", REPO))
    ap.add_argument("--ref", help="tag or branch to install (default: newest tag, else the default branch)")
    ap.add_argument("--keep-clone", action="store_true", help="uninstall, but keep the source checkout")
    a = ap.parse_args(argv)
    try:
        if a.verb == "install":
            out = install(a.dir, repo=a.repo, ref=a.ref)
        elif a.verb == "uninstall":
            out = uninstall(a.dir, keep_clone=a.keep_clone)
        elif a.verb == "ensure":
            out = ensure_services(a.dir)
        else:
            out = status(a.dir)
    except (subprocess.CalledProcessError, OSError) as exc:
        print(f"tanukura-tensor {a.verb} failed: {exc}", file=sys.stderr)
        return 1
    print(json.dumps(out, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
