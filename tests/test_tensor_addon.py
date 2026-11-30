"""tensor_addon: fetch the add-on at its newest tag, run its own scripts, and back it all out."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest

from tanukura_tui import tensor_addon

pytestmark = pytest.mark.skipif(subprocess.run(["git", "--version"], capture_output=True).returncode != 0,
                                reason="needs the git CLI")

# A stand-in add-on: install.py drops a marker next to the clone, uninstall.py removes it.
INSTALL = "from pathlib import Path\nPath('../marker').write_text(Path('VERSION').read_text())\n"
UNINSTALL = "from pathlib import Path\nPath('../marker').unlink(missing_ok=True)\n"


def _git(cwd: Path, *args: str) -> None:
    subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.invalid", *args],
                   cwd=cwd, check=True, capture_output=True)


def _upstream(tmp: Path, *, tag: bool) -> Path:
    src = tmp / "upstream"
    src.mkdir()
    _git(src, "init", "-q", "-b", "main")
    (src / "install.py").write_text(INSTALL)
    (src / "uninstall.py").write_text(UNINSTALL)
    (src / "VERSION").write_text("v0.1.0")
    _git(src, "add", ".")
    _git(src, "commit", "-q", "-m", "first")
    if tag:
        _git(src, "tag", "v0.1.0")
    (src / "VERSION").write_text("main")
    _git(src, "commit", "-q", "-am", "untagged work")
    return src


def test_install_takes_the_newest_tag_and_uninstall_restores_nothing_left(tmp_path: Path) -> None:
    src, dest = _upstream(tmp_path, tag=True), tmp_path / "addon" / "tanukura-tensor"
    out = tensor_addon.install(dest, repo=str(src), python=sys.executable)
    assert out["ref"] == "v0.1.0" and out["cloned"] and (tmp_path / "addon" / "marker").read_text() == "v0.1.0"
    assert tensor_addon.install(dest, repo=str(src), python=sys.executable)["cloned"]  # rerun: same, still ours
    assert tensor_addon.status(dest)["version"] == "v0.1.0"
    assert tensor_addon.uninstall(dest, python=sys.executable)["clone_removed"]
    assert not dest.exists() and not (tmp_path / "addon" / "marker").exists()
    assert tensor_addon.uninstall(dest, python=sys.executable)["reason"] == "not installed"  # idempotent
    assert tensor_addon.status(dest) == {"installed": False, "dir": str(dest)}


def test_no_tags_means_the_default_branch(tmp_path: Path) -> None:
    src, dest = _upstream(tmp_path, tag=False), tmp_path / "addon" / "tanukura-tensor"
    tensor_addon.install(dest, repo=str(src), python=sys.executable)
    assert (tmp_path / "addon" / "marker").read_text() == "main"


def test_a_clone_the_user_made_is_kept(tmp_path: Path) -> None:
    src, dest = _upstream(tmp_path, tag=True), tmp_path / "addon" / "tanukura-tensor"
    dest.parent.mkdir()
    _git(dest.parent, "clone", "-q", str(src), str(dest))
    assert not tensor_addon.install(dest, repo=str(src), python=sys.executable)["cloned"]
    out = tensor_addon.uninstall(dest, python=sys.executable)
    assert out["removed"] and not out["clone_removed"] and dest.exists()
    assert not (tmp_path / "addon" / "marker").exists()
