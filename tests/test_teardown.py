"""The uninstall must remove everything the install writes, and never half-finish."""

from __future__ import annotations

import json
import os
import sqlite3
import subprocess
import sys
from pathlib import Path

import pytest

from tanukura_tui.install_suite import install
from tanukura_tui.teardown import PUP_ALIAS_BEGIN, PUP_ALIAS_END, uninstall

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture()
def tree(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> dict[str, Path]:
    """A fake home holding every artifact an install writes."""
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "xdg"))
    monkeypatch.setenv("APPDATA", str(tmp_path / "appdata"))
    monkeypatch.setenv("TANUKURA_BENTO_HOME", str(tmp_path / "appdata" / "tanukura" / "bento"))
    monkeypatch.delenv("TANUKURA_BENTO_SUITE", raising=False)

    home = tmp_path / "home"
    home.mkdir()
    puppy = tmp_path / "xdg" / "code_puppy"
    plugin = puppy / "plugins" / "tanukura"
    plugin.mkdir(parents=True)
    (plugin / "__init__.py").write_text("from tanukura_bento.code_puppy import plugin\n", encoding="utf-8")
    personality = puppy / "plugins" / "personality"
    personality.mkdir()
    (personality / "__init__.py").write_text("from code_puppy.personality import PersonalityPlugin\n", encoding="utf-8")

    (puppy / "mcp.json").write_text(
        json.dumps({"servers": {"tanukura-bento": {"command": "bento-mcp"}, "other": {"command": "x"}}}),
        encoding="utf-8",
    )

    project = tmp_path / "repo"
    project_plugin = project / ".code_puppy" / "plugins" / "tanukura"
    project_plugin.mkdir(parents=True)
    (project_plugin / "__init__.py").write_text("from tanukura_bento import plugin\n", encoding="utf-8")

    (home / ".claude.json").write_text(
        json.dumps({"mcpServers": {"tanukura-bento": {}, "other": {}}}), encoding="utf-8"
    )
    commands = home / ".claude" / "commands"
    commands.mkdir(parents=True)
    (commands / "tanukura.md").write_text("# tanukura\n", encoding="utf-8")
    (commands / "t.md").write_text("# Tanukura TUI\n", encoding="utf-8")

    codex = home / ".codex"
    codex.mkdir()
    (codex / "config.toml").write_text(
        '[mcp_servers.tanukura_bento]\ncommand = "bento-mcp"\n\n[other]\nvalue = 1\n', encoding="utf-8"
    )

    cursor = home / ".cursor"
    (cursor / "skills" / "tanukura-bento").mkdir(parents=True)
    (cursor / "mcp.json").write_text(json.dumps({"mcpServers": {"tanukura-bento": {}}}), encoding="utf-8")
    (cursor / "skills" / "tanukura-bento" / "SKILL.md").write_text("# skill\n", encoding="utf-8")

    opencode = tmp_path / "appdata" / "opencode"
    opencode.mkdir(parents=True)
    (opencode / "opencode.jsonc").write_text(
        '{\n  // the schema lives here\n  "$schema": "https://opencode.ai/config.json",\n'
        '  "mcp": {"tanukura-bento": {}, "other": {}},\n}\n',
        encoding="utf-8",
    )

    shims = tmp_path / "shims"
    shims.mkdir()
    (shims / "pup.exe").write_text("", encoding="utf-8")
    (shims / "tanukura-pup.cmd").write_text("", encoding="utf-8")
    (shims / "tanukura-pup").write_text("", encoding="utf-8")
    monkeypatch.setenv("PATH", str(shims))

    profile = tmp_path / "Documents" / "PowerShell" / "Microsoft.PowerShell_profile.ps1"
    profile.parent.mkdir(parents=True)
    profile.write_text(
        "Set-Alias pup code-puppy\n\n"
        "# >>> tanukura-bento: pup alias >>>\n"
        "Set-Alias -Name pup -Value tanukura-pup -Scope Global -Force\n"
        "# <<< tanukura-bento: pup alias <<<\n",
        encoding="utf-8",
    )
    # never ask the real PowerShell for its profiles while the suite runs
    monkeypatch.setattr("tanukura_tui.teardown._powershell_profiles", lambda: [])

    bento = tmp_path / "appdata" / "tanukura" / "bento"
    (bento / "bin").mkdir(parents=True)
    (bento / "receipts").mkdir()
    (bento / "bin" / "bento_mcp_entry.py").write_text("", encoding="utf-8")
    (bento / "bin" / "bento-mcp.cmd").write_text("", encoding="utf-8")
    (bento / "renamed_entry.py").write_text("", encoding="utf-8")  # named only by the manifest
    (bento / "hub.db").write_text("runtime", encoding="utf-8")
    (bento / "receipts" / "receipts.db").write_text("runtime", encoding="utf-8")
    (bento / "loadout.json").write_text('{"theme": "urushi-vermilion"}', encoding="utf-8")
    (bento / "installation.json").write_text(
        json.dumps(
            {
                "version": "0.0.1",
                "mcp_entry_script": str(bento / "renamed_entry.py"),
                "mcp_cmd_shim": str(bento / "bin" / "bento-mcp.cmd"),
                "pup_shim": {
                    "cmd_shim": str(shims / "tanukura-pup.cmd"),
                    "sh_shim": str(shims / "tanukura-pup"),
                },
                "pup_alias": {"installed": True, "profiles": [str(profile)]},
            }
        ),
        encoding="utf-8",
    )

    settings = puppy / "tanukura"
    settings.mkdir()
    (settings / "config.json").write_text("{}", encoding="utf-8")

    db = puppy / "config.db"
    conn = sqlite3.connect(db)
    with conn:
        conn.executescript(
            """
            CREATE TABLE plugins (id TEXT PRIMARY KEY, declaration TEXT);
            CREATE TABLE plugin_requirements (id TEXT PRIMARY KEY, requirements_json TEXT);
            CREATE TABLE approved_files (path TEXT PRIMARY KEY, sha256 TEXT);
            CREATE TABLE settings (key TEXT PRIMARY KEY, value TEXT);
            """
        )
        conn.execute("INSERT INTO plugins VALUES ('tanukura', '{\"factory\": \"tanukura_bento\"}')")
        conn.execute("INSERT INTO plugins VALUES ('tanukura_tui', '{\"factory\": \"tanukura_tui\"}')")
        conn.execute('INSERT INTO plugins VALUES (\'personality\', \'{"settings": {"puppy_name": "Bytesize"}}\')')
        conn.execute("INSERT INTO plugin_requirements VALUES ('tanukura', '[\"pydantic-ai-pax\"]')")
        conn.execute("INSERT INTO approved_files VALUES (?, 'abc')", (str(plugin / "__init__.py"),))
        conn.execute("INSERT INTO settings VALUES ('tanukura.spinner', 'shuriken')")
        conn.execute("INSERT INTO settings VALUES ('display.spinner', 'shuriken')")
    conn.close()

    return {
        "home": home,
        "puppy": puppy,
        "project": project,
        "bento": bento,
        "plugin": plugin,
        "db": db,
        "shims": shims,
        "profile": profile,
        "opencode": opencode / "opencode.jsonc",
    }


def test_uninstall_restores_the_users_own_pup_alias(tree: dict[str, Path]) -> None:
    result = uninstall(home=tree["home"], projects=[tree["project"]])

    assert result["ok"] is True, result["errors"]
    assert ("pup-alias", str(tree["profile"])) in {(action["kind"], action["target"]) for action in result["actions"]}
    text = tree["profile"].read_text(encoding="utf-8")
    assert "tanukura-pup" not in text  # the block is gone
    assert "Set-Alias pup code-puppy" in text  # their own definition is back in charge


def test_a_dry_run_reports_the_alias_and_leaves_the_profile_alone(tree: dict[str, Path]) -> None:
    result = uninstall(home=tree["home"], projects=[tree["project"]], dry_run=True)

    assert any(action["kind"] == "pup-alias" for action in result["actions"])
    assert "# >>> tanukura-bento: pup alias >>>" in tree["profile"].read_text(encoding="utf-8")


def test_the_alias_markers_match_the_suites() -> None:
    """The block is written by the suite and removed here, so the sentinels have to agree."""
    source = ROOT.parent / "tanukura-bento-suite" / "src" / "tanukura_bento" / "pup_alias.py"
    if not source.is_file():
        pytest.skip("the suite checkout is not next to this one")
    text = source.read_text(encoding="utf-8")
    assert f'PUP_ALIAS_BEGIN = "{PUP_ALIAS_BEGIN}"' in text
    assert f'PUP_ALIAS_END = "{PUP_ALIAS_END}"' in text


def test_uninstall_removes_everything_the_install_writes(tree: dict[str, Path]) -> None:
    result = uninstall(home=tree["home"], projects=[tree["project"]])

    assert result["ok"] is True, result["errors"]
    assert result["errors"] == []

    # plugin directories, both scopes; and the settings folder
    assert not tree["plugin"].exists()
    assert not (tree["project"] / ".code_puppy" / "plugins" / "tanukura").exists()
    assert not (tree["puppy"] / "tanukura").exists()
    # a plugin that merely lives next door survives
    assert (tree["puppy"] / "plugins" / "personality" / "__init__.py").is_file()


def test_uninstall_clears_the_config_db_rows(tree: dict[str, Path]) -> None:
    uninstall(home=tree["home"], projects=[tree["project"]])

    conn = sqlite3.connect(tree["db"])
    try:
        assert conn.execute("SELECT id FROM plugins").fetchall() == [("personality",)]
        assert conn.execute("SELECT id FROM plugin_requirements").fetchall() == []
        assert conn.execute("SELECT path FROM approved_files").fetchall() == []
        assert conn.execute("SELECT key FROM settings").fetchall() == [("display.spinner",)]
    finally:
        conn.close()


def test_uninstall_edits_every_harness_config_in_place(tree: dict[str, Path]) -> None:
    uninstall(home=tree["home"], projects=[tree["project"]])

    puppy_mcp = json.loads((tree["puppy"] / "mcp.json").read_text(encoding="utf-8"))
    assert puppy_mcp["servers"] == {"other": {"command": "x"}}

    claude = json.loads((tree["home"] / ".claude.json").read_text(encoding="utf-8"))
    assert claude["mcpServers"] == {"other": {}}

    cursor = json.loads((tree["home"] / ".cursor" / "mcp.json").read_text(encoding="utf-8"))
    assert cursor["mcpServers"] == {}

    opencode = json.loads(tree["opencode"].read_text(encoding="utf-8"))
    assert opencode["mcp"] == {"other": {}}
    assert opencode["$schema"] == "https://opencode.ai/config.json"  # comments stripped, URL intact

    codex = (tree["home"] / ".codex" / "config.toml").read_text(encoding="utf-8")
    assert "tanukura" not in codex
    assert "[other]" in codex and "value = 1" in codex


def test_a_config_with_comments_is_backed_up_before_the_rewrite(tree: dict[str, Path]) -> None:
    result = uninstall(home=tree["home"], projects=[tree["project"]])

    backup = tree["opencode"].with_name(tree["opencode"].name + ".tanukura-backup")
    assert backup.is_file()
    assert "the schema lives here" in backup.read_text(encoding="utf-8")
    assert any(".tanukura-backup" in note for note in result["kept"])


def test_uninstall_removes_the_skill_and_command_files(tree: dict[str, Path]) -> None:
    uninstall(home=tree["home"], projects=[tree["project"]])

    assert not (tree["home"] / ".claude" / "commands" / "tanukura.md").exists()
    assert not (tree["home"] / ".claude" / "commands" / "t.md").exists()
    assert not (tree["home"] / ".cursor" / "skills" / "tanukura-bento").exists()


def test_uninstall_removes_every_shim_the_manifest_names(tree: dict[str, Path]) -> None:
    uninstall(home=tree["home"], projects=[tree["project"]])

    assert not (tree["bento"] / "installation.json").exists()
    assert not (tree["bento"] / "bin").exists()
    assert not (tree["bento"] / "renamed_entry.py").exists()  # only the manifest knew this one
    assert not (tree["shims"] / "tanukura-pup.cmd").exists()
    assert not (tree["shims"] / "tanukura-pup").exists()
    assert (tree["shims"] / "pup.exe").is_file()  # `pup` itself is not ours


def test_a_plain_run_reports_bentos_runtime_state_instead_of_deleting_it(tree: dict[str, Path]) -> None:
    result = uninstall(home=tree["home"], projects=[tree["project"]])

    assert (tree["bento"] / "hub.db").is_file()
    assert (tree["bento"] / "receipts" / "receipts.db").is_file()
    assert not (tree["bento"] / "loadout.json").exists()
    assert any("--purge" in note for note in result["kept"])


def test_purge_takes_the_whole_bento_home(tree: dict[str, Path]) -> None:
    result = uninstall(home=tree["home"], projects=[tree["project"]], purge=True)

    assert result["ok"] is True
    assert not tree["bento"].exists()
    assert not tree["bento"].parent.exists()  # `%APPDATA%/tanukura` had no other tenant
    assert not (tree["shims"] / "tanukura-pup.cmd").exists()


def test_a_dry_run_reports_without_touching_anything(tree: dict[str, Path]) -> None:
    result = uninstall(home=tree["home"], projects=[tree["project"]], dry_run=True)

    assert result["ok"] is True
    assert result["dry_run"] is True
    assert result["actions"]
    assert tree["plugin"].is_dir()
    assert (tree["puppy"] / "tanukura" / "config.json").is_file()


def test_keep_settings_leaves_the_loadout_behind(tree: dict[str, Path]) -> None:
    result = uninstall(home=tree["home"], keep_settings=True)

    assert str(tree["puppy"] / "tanukura") in result["kept"]
    assert str(tree["bento"] / "loadout.json") in result["kept"]
    assert (tree["puppy"] / "tanukura" / "config.json").is_file()
    assert (tree["bento"] / "loadout.json").is_file()


def test_a_second_run_is_a_no_op(tree: dict[str, Path]) -> None:
    uninstall(home=tree["home"], projects=[tree["project"]])
    again = uninstall(home=tree["home"], projects=[tree["project"]])

    assert again["ok"] is True
    assert again["actions"] == []


def test_a_broken_harness_config_does_not_stop_the_rest(tree: dict[str, Path]) -> None:
    gemini = tree["home"] / ".gemini"
    gemini.mkdir()
    (gemini / "settings.json").write_text("{not json", encoding="utf-8")

    result = uninstall(home=tree["home"], projects=[tree["project"]])

    assert result["ok"] is False
    assert any("settings.json" in error for error in result["errors"])
    assert not tree["plugin"].exists()  # the rest of the removal still happened


def test_a_dry_run_install_builds_the_bento_command(tmp_path: Path) -> None:
    suite = tmp_path / "suite"
    (suite / "src" / "tanukura_bento").mkdir(parents=True)
    exe = suite / (".venv/Scripts/bento.exe" if os.name == "nt" else ".venv/bin/bento")
    exe.parent.mkdir(parents=True)
    exe.write_text("", encoding="utf-8")

    result = install(suite=suite, targets=["code-puppy"], dry_run=True)

    assert result["ok"] is True
    assert result["results"][0]["command"][-2:] == ["install", "code-puppy"]
    assert result["results"][0]["returncode"] is None


def test_a_dry_run_install_of_a_project_scope_uses_install_puppy(tmp_path: Path) -> None:
    suite = tmp_path / "suite"
    (suite / "src" / "tanukura_bento").mkdir(parents=True)
    exe = suite / (".venv/Scripts/bento.exe" if os.name == "nt" else ".venv/bin/bento")
    exe.parent.mkdir(parents=True)
    exe.write_text("", encoding="utf-8")

    result = install(suite=suite, projects=[tmp_path / "repo"], dry_run=True)

    command = result["results"][0]["command"]
    assert command[1:3] == ["install-puppy", "--project"]
    assert command[3] == str((tmp_path / "repo").resolve())


def test_the_root_script_runs_without_the_package(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """`python uninstall.py --dry-run` must work with no venv and no installed package."""
    fake_home = tmp_path / "home"
    fake_home.mkdir()
    fake_bin = tmp_path / "bin"
    fake_bin.mkdir()
    for name, value in (
        ("USERPROFILE", fake_home),
        ("HOME", fake_home),
        ("XDG_CONFIG_HOME", tmp_path / "xdg"),
        ("APPDATA", tmp_path / "appdata"),
        ("TANUKURA_BENTO_HOME", tmp_path / "bento"),
        ("PATH", fake_bin),
    ):
        monkeypatch.setenv(name, str(value))

    done = subprocess.run(
        [sys.executable, str(ROOT / "uninstall.py"), "--dry-run", "--json"],
        capture_output=True,
        text=True,
        check=False,
        cwd=str(ROOT),
    )

    assert done.returncode == 0, done.stderr
    assert json.loads(done.stdout)["actions"] == []
