"""Remove everything Tanukura installed, so Code Puppy is vanilla again.

Standard library only: no import of `tanukura_bento`, no import of the rest of this
package. When the takeover is broken, this module *is* the way back, so it cannot depend
on the thing it is removing. It removes by discovery — anything in a known location that
mentions `tanukura` — so it keeps working when the installer grows a new artifact, and it
reads Bento's own `installation.json` to learn where the shims actually went and which
PowerShell profiles got the `pup` → `tanukura-pup` alias. That alias goes in as a marked
block, so pulling it out hands `pup` back to whatever the profile defined before.

Runtime state in Bento's home (`hub.db`, receipts, telemetry) is left alone and reported;
`purge=True` deletes the whole home for a scorched-earth revert.

The harness table below mirrors `tanukura_bento.installer.resolve_harness_paths`; keep
the two in step when a harness moves its config. Installing lives in `install_suite.py`,
which this module never imports.
"""

from __future__ import annotations

import codecs
import contextlib
import dataclasses
import json
import os
import re
import shutil
import sqlite3
import subprocess
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

__all__ = [
    "Action",
    "Harness",
    "bento_home",
    "code_puppy_home",
    "harnesses",
    "uninstall",
]

MARKER = "tanukura"
MCP_KEY = "tanukura-bento"
CODEX_SECTION = "mcp_servers.tanukura_bento"
PUP_SHIMS = ("tanukura-pup", "tanukura-pup.cmd")
_BIN_SHIMS = ("bento_mcp_entry.py", "bento-mcp", "bento-mcp.cmd", "bento-tui.cmd", "bento-dash.cmd")

#: The `pup` → `tanukura-pup` alias the installer appends to PowerShell profiles. Keep these
#: markers in step with `tanukura_bento.installer.install_pup_alias`.
PUP_ALIAS_BEGIN = "# >>> tanukura-bento: pup alias >>>"
PUP_ALIAS_END = "# <<< tanukura-bento: pup alias <<<"
_PUP_ALIAS_BLOCK_RE = re.compile(
    rf"(?ms)^{re.escape(PUP_ALIAS_BEGIN)}[^\n]*\n.*?^{re.escape(PUP_ALIAS_END)}[^\n]*\n?"
)

_CODEX_SECTION_RE = re.compile(r"(?ms)^\[mcp_servers\.tanukura[^\]]*\]\s*\n.*?(?=^\[|\Z)")
_TRAILING_COMMA_RE = re.compile(r",(\s*[}\]])")

#: Code Puppy's own `config.db` tables that can hold a Tanukura record.
_CONFIG_DB_FILTERS: tuple[tuple[str, str, tuple[str, ...]], ...] = (
    (
        "plugins",
        "id LIKE ? OR declaration LIKE ? OR declaration LIKE ?",
        ("%tanukura%", "%tanukura_bento%", "%tanukura_tui%"),
    ),
    ("plugin_requirements", "id LIKE ? OR requirements_json LIKE ?", ("%tanukura%", "%tanukura%")),
    ("approved_files", "path LIKE ?", ("%tanukura%",)),
    ("settings", "key LIKE ?", ("%tanukura%",)),
)


# ---------------------------------------------------------------------------
# Where things live
# ---------------------------------------------------------------------------


def code_puppy_home(home: Path | None = None) -> Path:
    """Code Puppy's config directory: `$XDG_CONFIG_HOME/code_puppy` or `~/.code_puppy`."""
    xdg = os.environ.get("XDG_CONFIG_HOME", "").strip()
    if xdg:
        return Path(xdg) / "code_puppy"
    return (home or Path.home()) / ".code_puppy"


def bento_home() -> Path:
    """Bento's state directory, honouring `TANUKURA_BENTO_HOME` like the installer does."""
    override = os.environ.get("TANUKURA_BENTO_HOME", "").strip()
    if override:
        return Path(override)
    if os.name == "nt":
        appdata = os.environ.get("APPDATA", "").strip()
        base = Path(appdata) if appdata else Path.home() / "AppData" / "Roaming"
        return base / "tanukura" / "bento"
    data = os.environ.get("XDG_DATA_HOME", "").strip()
    return (Path(data) if data else Path.home() / ".local" / "share") / "tanukura" / "bento"


@dataclass(frozen=True)
class Harness:
    """One AI harness and the files Tanukura writes into it."""

    id: str
    display: str
    root: Path
    config: Path
    format: str  # "json" | "opencode" | "toml"
    extras: tuple[Path, ...] = ()


def harnesses(home: Path | None = None) -> tuple[Harness, ...]:
    """Every supported harness, with the same paths `tanukura_bento` installs into."""
    home = (home or Path.home()).resolve()
    appdata = Path(os.environ.get("APPDATA", str(home / "AppData" / "Roaming")))
    opencode = home / ".config" / "opencode"
    if not opencode.exists() and os.name == "nt" and (appdata / "opencode").exists():
        opencode = appdata / "opencode"
    opencode_cfg = opencode / "opencode.jsonc"
    if not opencode_cfg.exists() and (opencode / "opencode.json").exists():
        opencode_cfg = opencode / "opencode.json"
    gemini = home / ".gemini"
    antigravity = gemini / "config"
    claude = home / ".claude"
    cursor = home / ".cursor"
    codex = home / ".codex"
    windsurf = home / ".codeium" / "windsurf"
    puppy = code_puppy_home(home)
    return (
        Harness("code-puppy", "Code Puppy", puppy, puppy / "mcp.json", "json"),
        Harness(
            "antigravity",
            "Google Antigravity",
            antigravity,
            antigravity / "mcp_config.json",
            "json",
            (antigravity / "skills" / "tanukura-bento" / "SKILL.md",),
        ),
        Harness("gemini-cli", "Gemini CLI", gemini, gemini / "settings.json", "json"),
        Harness(
            "claude-code",
            "Claude Code",
            claude,
            home / ".claude.json",
            "json",
            (claude / "commands" / "tanukura.md", claude / "commands" / "t.md"),
        ),
        Harness(
            "cursor",
            "Cursor",
            cursor,
            cursor / "mcp.json",
            "json",
            (cursor / "skills" / "tanukura-bento" / "SKILL.md",),
        ),
        Harness("opencode", "OpenCode", opencode, opencode_cfg, "opencode"),
        Harness(
            "codex",
            "OpenAI Codex CLI",
            codex,
            codex / "config.toml",
            "toml",
            (codex / "skills" / "tanukura-bento" / "SKILL.md",),
        ),
        Harness("windsurf", "Windsurf", windsurf, windsurf / "mcp_config.json", "json"),
    )


# ---------------------------------------------------------------------------
# Uninstall
# ---------------------------------------------------------------------------


@dataclass
class Action:
    """One thing the uninstall did, or would do with `dry_run`."""

    kind: str
    target: str


class _Plan:
    """Collects removals, performs them unless `dry_run`, and never raises at the caller."""

    def __init__(self, *, dry_run: bool) -> None:
        self.dry_run = dry_run
        self.actions: list[Action] = []
        self.errors: list[str] = []
        self.kept: list[str] = []

    def remove(self, path: Path, *, kind: str = "path") -> bool:
        """Delete a file or directory tree; a failure is recorded, not raised."""
        if not path.exists() and not path.is_symlink():
            return False
        self.actions.append(Action(kind, str(path)))
        if self.dry_run:
            return True
        try:
            if path.is_dir() and not path.is_symlink():
                shutil.rmtree(path)
            else:
                path.unlink()
        except OSError as exc:
            self.errors.append(f"{path}: {exc}")
            return False
        return True

    def remove_if_empty(self, path: Path, *, kind: str = "dir") -> bool:
        """Delete a directory only when nothing else lives in it."""
        if not path.is_dir():
            return False
        with contextlib.suppress(OSError):
            if not any(path.iterdir()):
                return self.remove(path, kind=kind)
        return False

    def record(self, kind: str, target: str) -> None:
        """Note a change made outside `remove`, e.g. a database row."""
        self.actions.append(Action(kind, target))


def _mentions(path: Path) -> bool:
    """True when a text file names Tanukura."""
    with contextlib.suppress(OSError):
        if path.is_file():
            return MARKER in path.read_text(encoding="utf-8", errors="replace").lower()
    return False


def _strip_jsonc(text: str) -> str:
    """Drop `//` and `/* */` comments without touching strings, then trailing commas."""
    out: list[str] = []
    index, size = 0, len(text)
    in_string = False
    while index < size:
        char = text[index]
        if in_string:
            out.append(char)
            if char == "\\" and index + 1 < size:
                out.append(text[index + 1])
                index += 2
                continue
            if char == '"':
                in_string = False
            index += 1
            continue
        if char == '"':
            in_string = True
            out.append(char)
            index += 1
            continue
        if text.startswith("//", index):
            end = text.find("\n", index)
            index = size if end < 0 else end
            continue
        if text.startswith("/*", index):
            end = text.find("*/", index + 2)
            index = size if end < 0 else end + 2
            continue
        out.append(char)
        index += 1
    return _TRAILING_COMMA_RE.sub(r"\1", "".join(out))


def _parse_config(text: str) -> tuple[dict[str, Any], bool]:
    """Parse JSON (strictly) or JSONC; the flag says whether the text needed stripping."""
    try:
        doc = json.loads(text)
        strict = True
    except json.JSONDecodeError:
        doc = json.loads(_strip_jsonc(text))
        strict = False
    return (doc if isinstance(doc, dict) else {}), strict


def _read_manifest(path: Path) -> dict[str, Any]:
    """`installation.json` when it parses, an empty mapping otherwise — it is optional."""
    try:
        doc, _ = _parse_config(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return doc


def _write_atomic(path: Path, text: str, *, encoding: str = "utf-8", errors: str | None = None) -> None:
    """Write through a sibling temp file so a crash cannot leave a truncated config."""
    tmp = path.with_name(path.name + ".tanukura-tmp")
    try:
        tmp.write_text(text, encoding=encoding, errors=errors)
        os.replace(tmp, path)
    finally:
        with contextlib.suppress(OSError):
            tmp.unlink(missing_ok=True)


def _back_up(plan: _Plan, path: Path, text: str) -> None:
    """Keep the original of a file whose comments cannot survive a JSON rewrite."""
    backup = path.with_name(path.name + ".tanukura-backup")
    note = f"{backup} (original {path.name}: comments cannot round-trip through JSON)"
    if plan.dry_run:
        plan.kept.append(note)
        return
    try:
        backup.write_text(text, encoding="utf-8")
    except OSError as exc:
        plan.errors.append(f"{backup}: {exc}")
        return
    plan.kept.append(note)


def _plugin_dirs(plan: _Plan, puppy: Path, projects: Sequence[str | Path]) -> None:
    """Remove every Tanukura plugin directory, in user scope and in each project."""
    roots = [puppy / "plugins"]
    roots += [Path(p).expanduser() / ".code_puppy" / "plugins" for p in projects]
    for root in roots:
        if not root.is_dir():
            continue
        for child in sorted(root.iterdir()):
            if not child.is_dir():
                continue
            if MARKER in child.name.lower() or any(
                _mentions(child / n) for n in ("__init__.py", "register_callbacks.py")
            ):
                plan.remove(child, kind="plugin")


def _uc_wrappers(plan: _Plan, puppy: Path) -> None:
    """Remove the Universal Constructor `bento/*.py` wrappers of a 0.0.x install."""
    for folder in (puppy / "plugins" / "universal_constructor" / "bento", puppy / "tools" / "bento"):
        if not folder.is_dir():
            continue
        for item in sorted(folder.iterdir()):
            if item.is_file() and (MARKER in str(item).lower() or _mentions(item)):
                plan.remove(item, kind="uc-wrapper")
        plan.remove_if_empty(folder)


def _config_rows(plan: _Plan, puppy: Path) -> None:
    """Delete Code Puppy's `config.db` records for Tanukura, table by table."""
    db = puppy / "config.db"
    if not db.is_file():
        return
    try:
        conn = sqlite3.connect(db, timeout=10)
    except sqlite3.Error as exc:
        plan.errors.append(f"{db}: {exc}")
        return
    try:
        for table, where, args in _CONFIG_DB_FILTERS:
            try:
                rows = conn.execute(f"SELECT rowid FROM {table} WHERE {where}", args).fetchall()
            except sqlite3.Error:
                continue  # table absent in this Code Puppy version
            for (rowid,) in rows:
                plan.record("db-row", f"{table}#{rowid}")
                if not plan.dry_run:
                    with contextlib.suppress(sqlite3.Error):
                        conn.execute(f"DELETE FROM {table} WHERE rowid = ?", (rowid,))
        if not plan.dry_run:
            conn.commit()
    except sqlite3.Error as exc:
        plan.errors.append(f"{db}: {exc}")
    finally:
        conn.close()


def _mcp_entry(plan: _Plan, harness: Harness) -> None:
    """Drop Tanukura's server entry from one harness config, leaving the rest alone."""
    path = harness.config
    if not path.is_file():
        return
    if harness.format == "toml":
        _codex_section(plan, path)
        return
    try:
        text = path.read_text(encoding="utf-8")
        doc, strict = _parse_config(text)
    except (OSError, ValueError) as exc:
        plan.errors.append(f"{path}: {exc}")
        return
    buckets = ("mcp",) if harness.format == "opencode" else ("mcpServers", "servers")
    removed = False
    for bucket in buckets:
        servers = doc.get(bucket)
        if not isinstance(servers, dict):
            continue
        for name in [key for key in servers if MARKER in str(key).lower()]:
            del servers[name]
            plan.record("mcp-entry", f"{path}::{bucket}.{name}")
            removed = True
    if not removed:
        return
    if not strict:
        _back_up(plan, path, text)
    if plan.dry_run:
        return
    try:
        _write_atomic(path, json.dumps(doc, indent=2) + "\n")
    except OSError as exc:
        plan.errors.append(f"{path}: {exc}")


def _codex_section(plan: _Plan, path: Path) -> None:
    """Remove `[mcp_servers.tanukura_bento]` from Codex's `config.toml`."""
    try:
        text = path.read_text(encoding="utf-8")
    except OSError as exc:
        plan.errors.append(f"{path}: {exc}")
        return
    if not _CODEX_SECTION_RE.search(text):
        return
    plan.record("mcp-entry", f"{path}::[{CODEX_SECTION}]")
    if plan.dry_run:
        return
    try:
        _write_atomic(path, _CODEX_SECTION_RE.sub("", text))
    except OSError as exc:
        plan.errors.append(f"{path}: {exc}")


def _extras(plan: _Plan, harness: Harness) -> None:
    """Delete the skill and slash-command markdown Tanukura wrote."""
    for extra in harness.extras:
        if not extra.is_file():
            continue
        if MARKER not in str(extra).lower() and not _mentions(extra):
            continue  # `t.md` is shared with other tools until Tanukura writes it
        plan.remove(extra, kind="skill")
        plan.remove_if_empty(extra.parent)


def _recorded_profiles(manifest: dict[str, Any]) -> list[Path]:
    """The PowerShell profiles the install recorded in `installation.json`."""
    alias = manifest.get("pup_alias")
    if not isinstance(alias, dict):
        return []
    profiles = alias.get("profiles") or []
    return [Path(value) for value in profiles if isinstance(value, str) and value]


def _powershell_profiles() -> list[Path]:
    """What PowerShell says its profiles are — the fallback when the manifest is gone."""
    profiles: list[Path] = []
    for shell in ("powershell", "pwsh"):
        exe = shutil.which(shell)
        if exe is None:
            continue
        with contextlib.suppress(OSError, subprocess.SubprocessError):
            done = subprocess.run(
                [exe, "-NoProfile", "-Command", "$PROFILE"],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=20,
                check=False,
            )
            text = done.stdout.strip()
            if done.returncode == 0 and text:
                profiles.append(Path(text))
    return profiles


def _read_profile(path: Path) -> tuple[str, str]:
    """A profile's text, and the encoding to write it back in (a BOM stays a BOM)."""
    raw = path.read_bytes()
    if raw.startswith(codecs.BOM_UTF8):
        return raw.decode("utf-8-sig"), "utf-8-sig"
    return raw.decode("utf-8", errors="surrogateescape"), "utf-8"


def _pup_alias(plan: _Plan, manifest: dict[str, Any]) -> None:
    """Take the `pup` → `tanukura-pup` alias back out of every profile that got one.

    It went in as a marked block appended to the profile, so removing it hands `pup` back to
    whatever the profile defined before — or to Code Puppy's own shim when it defined
    nothing at all.
    """
    for path in list(dict.fromkeys(_recorded_profiles(manifest) or _powershell_profiles())):
        if not path.is_file():
            continue
        try:
            text, encoding = _read_profile(path)
        except OSError as exc:
            plan.errors.append(f"{path}: {exc}")
            continue
        if not _PUP_ALIAS_BLOCK_RE.search(text):
            continue
        plan.record("pup-alias", str(path))
        if plan.dry_run:
            continue
        try:
            _write_atomic(path, _PUP_ALIAS_BLOCK_RE.sub("", text), encoding=encoding, errors="surrogateescape")
        except OSError as exc:
            plan.errors.append(f"{path}: {exc}")


def _shim_paths(home: Path, manifest: dict[str, Any]) -> list[Path]:
    """Every shim path: what `installation.json` recorded, plus the conventional names."""
    paths = [home / "bin" / name for name in _BIN_SHIMS]
    for key in ("mcp_entry_script", "mcp_cmd_shim", "tui_cmd_shim", "dash_cmd_shim"):
        value = manifest.get(key)
        if isinstance(value, str) and value:
            paths.append(Path(value))
    pup = manifest.get("pup_shim")
    if isinstance(pup, dict):
        for key in ("cmd_shim", "sh_shim"):
            value = pup.get(key)
            if isinstance(value, str) and value:
                paths.append(Path(value))
    found = shutil.which("pup")
    pup_dir = Path(found).resolve().parent if found else home / "bin"
    paths.extend(pup_dir / name for name in PUP_SHIMS)
    return list(dict.fromkeys(paths))


def _bento_files(
    plan: _Plan, home: Path, *, manifest: dict[str, Any], keep_settings: bool, purge: bool
) -> None:
    """Remove what the install wrote into Bento's home, and say what it is leaving behind."""
    for shim in _shim_paths(home, manifest):
        plan.remove(shim, kind="shim")

    if purge:
        plan.remove(home, kind="bento-home")
        plan.remove_if_empty(home.parent)  # `%APPDATA%/tanukura` once Bento is the only tenant
        return

    plan.remove(home / "installation.json", kind="bento-meta")

    loadout = home / "loadout.json"
    if keep_settings and loadout.is_file():
        plan.kept.append(str(loadout))
    else:
        plan.remove(loadout, kind="settings")

    plan.remove_if_empty(home / "bin")
    plan.remove_if_empty(home)
    plan.remove_if_empty(home.parent)

    # Runtime state (`hub.db`, receipts, telemetry) is not ours to delete silently.
    if not plan.dry_run and home.is_dir():
        leftovers = sorted(item.name for item in home.iterdir())
        if leftovers:
            shown = ", ".join(leftovers[:6]) + ("…" if len(leftovers) > 6 else "")
            plan.kept.append(f"{home} — runtime state ({shown}); pass --purge to delete it")


def uninstall(
    *,
    projects: Sequence[str | Path] = (),
    keep_settings: bool = False,
    purge: bool = False,
    dry_run: bool = False,
    home: Path | None = None,
    bento: Path | None = None,
) -> dict[str, Any]:
    """Remove everything Tanukura installed, in one pass, never aborting on one failure."""
    home = (home or Path.home()).resolve()
    puppy = code_puppy_home(home)
    plan = _Plan(dry_run=dry_run)

    _bento = bento or bento_home()
    manifest = _read_manifest(_bento / "installation.json")

    _plugin_dirs(plan, puppy, projects)
    _uc_wrappers(plan, puppy)
    _config_rows(plan, puppy)
    for harness in harnesses(home):
        _mcp_entry(plan, harness)
        _extras(plan, harness)
    _pup_alias(plan, manifest)
    _bento_files(plan, _bento, manifest=manifest, keep_settings=keep_settings, purge=purge)

    settings = puppy / "tanukura"
    if keep_settings and settings.is_dir():
        plan.kept.append(str(settings))
    else:
        plan.remove(settings, kind="settings")

    return {
        "ok": not plan.errors,
        "dry_run": dry_run,
        "actions": [dataclasses.asdict(action) for action in plan.actions],
        "errors": plan.errors,
        "kept": plan.kept,
    }
