"""The add-on's services start hidden and idempotently, and the drawer never waits on them.

No real process, socket or scheduler here: `ensure_services` gets a fake runner, and the
supervisor gets fake ensure/post/delete callables.
"""

from __future__ import annotations

import os
import subprocess
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

from tanukura_tui import tensor_addon, tensor_supervisor

HIDDEN = getattr(subprocess, "CREATE_NO_WINDOW", 0)
GOOD = {"serve-status": {"pid": 11, "port": 18765, "healthy": True, "started_now": True},
        "serve-bridge": {"pid": 12, "port": 18766, "healthy": True, "started_now": True}}


def _clone(tmp_path: Path, *, venv: bool = True, config: str | None = None) -> Path:
    dest = tmp_path / "addon"
    (dest / ".git").mkdir(parents=True)
    if venv:
        py = dest / ".venv" / "Scripts" / "python.exe" if os.name == "nt" else dest / ".venv" / "bin" / "python"
        py.parent.mkdir(parents=True)
        py.write_text("", encoding="utf-8")
    if config is not None:
        (dest / "tensor.toml").write_text(config, encoding="utf-8")
    return dest


class Runner:
    def __init__(self, stdout: str = '{"serve-status": {"pid": 11, "port": 18765, "healthy": true, "started_now": true}}',
                 returncode: int = 0, stderr: str = ""):
        self.calls: list[tuple[list[str], dict]] = []
        self.stdout, self.returncode, self.stderr = stdout, returncode, stderr

    def __call__(self, argv, **kw):
        self.calls.append(([str(a) for a in argv], kw))
        return SimpleNamespace(stdout=self.stdout, stderr=self.stderr, returncode=self.returncode)


def test_ensure_services_runs_the_addon_hidden_from_its_own_venv(tmp_path):
    dest = _clone(tmp_path)
    runner = Runner()
    out = tensor_addon.ensure_services(dest, run=runner)

    assert out["installed"] and out["autostart"] and out["services"]["serve-status"]["port"] == 18765
    argv, kw = runner.calls[0]
    assert argv[:4] == [str(tensor_addon.venv_python(dest)), "-m", "tanukura_tensor.cli", "services"]
    assert argv[4] == "ensure"
    assert kw["cwd"] == dest and kw["creationflags"] == HIDDEN and kw["capture_output"] is True
    assert kw["encoding"] == "utf-8" and kw["errors"] == "replace"
    assert kw["stdin"] == subprocess.DEVNULL
    assert kw["env"]["PYTHONUTF8"] == "1"


def test_default_dir_discovers_sibling_workspace_checkout(tmp_path, monkeypatch):
    monkeypatch.delenv("TANUKURA_TENSOR_DIR", raising=False)
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "empty-localappdata"))
    sibling = tmp_path / "workspace" / "tanukura-tensor"
    (sibling / ".git").mkdir(parents=True)
    py = sibling / ".venv" / "Scripts" / "python.exe" if os.name == "nt" else sibling / ".venv" / "bin" / "python"
    py.parent.mkdir(parents=True)
    py.write_text("", encoding="utf-8")
    monkeypatch.setattr(tensor_addon, "_sibling_workspace_dir", lambda: sibling)
    assert tensor_addon.default_dir() == sibling


def test_ensure_services_does_nothing_when_the_addon_is_not_installed(tmp_path):
    runner = Runner()
    out = tensor_addon.ensure_services(tmp_path / "nothing", run=runner)
    assert out == {"installed": False, "dir": str(tmp_path / "nothing")}
    assert not runner.calls


def test_ensure_services_does_nothing_without_a_venv(tmp_path):
    dest = _clone(tmp_path, venv=False)
    runner = Runner()
    out = tensor_addon.ensure_services(dest, run=runner)
    assert out["installed"] is False and "venv" in out["reason"]
    assert not runner.calls


def test_the_config_switch_brings_back_starting_the_services_by_hand(tmp_path):
    dest = _clone(tmp_path, config="[tensor]\nautostart_with_tui = false\n")
    runner = Runner()
    out = tensor_addon.ensure_services(dest, run=runner)

    assert out["installed"] and out["autostart"] is False
    assert not runner.calls
    assert tensor_addon.autostart_with_tui(dest) is False


def test_autostart_defaults_to_true_without_a_config(tmp_path):
    assert tensor_addon.autostart_with_tui(_clone(tmp_path)) is True


def test_a_failed_ensure_reports_what_the_addon_said(tmp_path):
    dest = _clone(tmp_path)
    runner = Runner(stdout="", stderr="port 18765 is held by another process\n", returncode=1)
    out = tensor_addon.ensure_services(dest, run=runner)
    assert "held by another process" in out["error"]


def test_a_service_conflict_is_reported_and_no_lease_is_taken(tmp_path):
    posts = []
    sup = tensor_supervisor.Supervisor(
        dest=_clone(tmp_path), interval=0.01,
        ensure=lambda _d: {"installed": True, "autostart": True,
                           "services": {"serve-status": {"pid": None, "port": 18765, "healthy": False,
                                                         "started_now": False,
                                                         "error": "port 18765 is held by another process"}}},
        post=lambda url, body: posts.append((url, body)), delete=lambda url: {})
    sup.start()
    _wait_for(sup, tensor_supervisor.CONFLICT)

    assert "held by another process" in sup.snapshot()["detail"]
    assert sup.snapshot()["state"] == tensor_supervisor.CONFLICT
    assert not posts


@pytest.mark.parametrize("result", [
    {"installed": False, "reason": "tanukura-tensor is not installed"},
    {"installed": True, "autostart": False},
])
def test_off_when_the_addon_is_missing_or_switched_off(tmp_path, result):
    sup = tensor_supervisor.Supervisor(dest=_clone(tmp_path), ensure=lambda _d: result,
                                       post=lambda u, b: pytest.fail("no lease without services"))
    sup.start()
    _wait_for(sup, tensor_supervisor.OFF)
    assert sup.snapshot()["state"] == tensor_supervisor.OFF


def test_starting_does_not_block_the_drawer_and_ensures_once(tmp_path):
    ensured, posts = [], []

    def slow_ensure(_d):
        ensured.append(1)
        time.sleep(0.3)
        return {"installed": True, "autostart": True, "services": GOOD}

    sup = tensor_supervisor.Supervisor(dest=_clone(tmp_path), interval=0.05, ensure=slow_ensure,
                                       post=lambda url, body: posts.append((url, body)), delete=lambda url: {})
    began = time.monotonic()
    sup.start()
    sup.start()  # the drawer may ask twice; the same thread and the same lease
    assert time.monotonic() - began < 0.2
    assert sup.snapshot()["state"] == tensor_supervisor.STARTING

    _wait_for(sup, tensor_supervisor.READY)
    assert len(ensured) == 1
    url, body = posts[0]
    assert url == "http://127.0.0.1:18765/clients"
    assert body["client_id"] == sup.client_id and body["pid"] == os.getpid()

    time.sleep(0.12)  # the heartbeat renews with the same call
    assert len(posts) >= 2
    assert all(u == url and b["client_id"] == sup.client_id for u, b in posts)


def test_stopping_lets_the_lease_go_once(tmp_path):
    deleted = []
    sup = tensor_supervisor.Supervisor(dest=_clone(tmp_path), interval=0.01,
                                       ensure=lambda _d: {"installed": True, "autostart": True, "services": GOOD},
                                       post=lambda u, b: {}, delete=lambda url: deleted.append(url))
    sup.start()
    _wait_for(sup, tensor_supervisor.READY)

    sup.stop()
    sup.stop()  # atexit may be the second caller
    assert deleted == [f"http://127.0.0.1:18765/clients/{sup.client_id}"]
    assert sup._thread is not None and not sup._thread.is_alive()


def test_stop_before_start_is_harmless(tmp_path):
    deleted = []
    sup = tensor_supervisor.Supervisor(dest=_clone(tmp_path), delete=lambda url: deleted.append(url))
    sup.stop()
    assert not deleted


def test_the_supervisor_is_one_per_process(tmp_path):
    tensor_supervisor.reset()
    first = tensor_supervisor.supervisor()
    try:
        assert tensor_supervisor.supervisor() is first
    finally:
        tensor_supervisor.reset()
    assert tensor_supervisor.supervisor() is not first
    tensor_supervisor.reset()


def _wait_for(sup, state: str, timeout: float = 5.0) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline and sup.snapshot()["state"] != state:
        time.sleep(0.01)
    assert sup.snapshot()["state"] == state
