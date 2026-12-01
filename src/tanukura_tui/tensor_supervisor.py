"""Keep the add-on's two local services alive exactly as long as Code Puppy is open.

The drawer calls `supervisor().start()` when it opens. That starts the services hidden (once
per process: `tanukura_tensor.services.ensure` is idempotent anyway), registers this window's
lease with the status service, and renews it every 10 s from the same background thread — so
drawing never waits on a service. `stop()` lets the lease go; atexit and a polite SIGTERM/SIGINT
do it too. Two windows mean two leases: closing one leaves the services up for the other, and
the add-on's own idle timer stops them two minutes after the last one goes.

`snapshot()` is what the drawer paints: off (not installed, or `[tensor].autostart_with_tui =
false`), starting, ready, or a conflict/error with the message and the log to read.
"""

from __future__ import annotations

import atexit
import json
import os
import signal
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from collections.abc import Callable
from pathlib import Path

from tanukura_tui import tensor_addon

LEASE_INTERVAL_S = 10.0
STATUS_PORT = 8765
OFF, STARTING, READY, CONFLICT, ERROR = "off", "starting", "ready", "conflict", "error"


def _post(url: str, payload: dict) -> dict:
    req = urllib.request.Request(url, data=json.dumps(payload).encode(), method="POST",
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=3) as r:
        return json.loads(r.read() or b"{}")


def _delete(url: str) -> dict:
    req = urllib.request.Request(url, method="DELETE")
    with urllib.request.urlopen(req, timeout=3) as r:
        return json.loads(r.read() or b"{}")


class Supervisor:
    """One per Code Puppy window: start the services, hold a lease, renew it, let go on exit."""

    def __init__(self, *, dest: Path | None = None, client_id: str | None = None, interval: float = LEASE_INTERVAL_S,
                 ensure: Callable[..., dict] | None = None, post: Callable[[str, dict], dict] = _post,
                 delete: Callable[[str], dict] = _delete):
        self.dest = dest or tensor_addon.default_dir()
        self.client_id = client_id or f"code-puppy-{os.getpid()}-{uuid.uuid4().hex[:8]}"
        self.interval = interval
        self.started_at = time.time()
        self.port = STATUS_PORT
        self.state, self.detail = OFF, ""
        self._ensure = ensure or tensor_addon.ensure_services
        self._post, self._delete = post, delete
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    def snapshot(self) -> dict:
        """What the drawer paints, without touching the network or waiting for the thread."""
        with self._lock:
            return {"state": self.state, "detail": self.detail, "port": self.port, "client_id": self.client_id,
                    "log": str(self.dest / "state" / "logs" / "serve-status.log")}

    def _set(self, state: str, detail: str = "") -> None:
        with self._lock:
            self.state, self.detail = state, detail

    def start(self) -> None:
        """Idempotent and instant: the ensure + lease happen on a background thread."""
        with self._lock:
            if self._thread is not None:
                return
            self.state, self.detail = STARTING, ""
            self._thread = threading.Thread(target=self._run, name="tanukura-tensor-services", daemon=True)
        self._thread.start()

    def _run(self) -> None:
        result = self._ensure(self.dest)
        if not result.get("installed"):
            self._set(OFF, result.get("reason") or "tanukura-tensor is not installed")
            return
        if result.get("autostart") is False:
            self._set(OFF, "[tensor] autostart_with_tui = false")
            return
        if result.get("error"):
            self._set(ERROR, str(result["error"]))
            return
        services = result.get("services") or {}
        self.port = (services.get("serve-status") or {}).get("port") or STATUS_PORT
        broken = [f"{name}: {entry['error']}" for name, entry in services.items() if entry.get("error")]
        if broken:
            self._set(CONFLICT, "; ".join(broken))
            return
        if not self._lease():
            self._set(ERROR, f"the status service on port {self.port} did not accept a lease")
            return
        self._set(READY)
        while not self._stop.wait(self.interval):
            if self._lease():  # the same call renews it; a restarted status service gets it back
                self._set(READY)
            else:
                self._set(ERROR, f"lost the lease on port {self.port}")

    def _lease(self) -> bool:
        try:
            self._post(f"http://127.0.0.1:{self.port}/clients",
                       {"client_id": self.client_id, "pid": os.getpid(), "started": self.started_at})
        except (OSError, ValueError):
            return False
        return True

    def stop(self) -> None:
        """Let the lease go (idempotent). A lapsed lease expires on its own anyway."""
        with self._lock:
            if self._thread is None or self._stop.is_set():
                return
            self._stop.set()
            thread = self._thread
        try:
            self._delete(f"http://127.0.0.1:{self.port}/clients/{urllib.parse.quote(self.client_id, safe='')}")
        except (OSError, ValueError):
            pass
        if thread is not threading.current_thread():
            thread.join(timeout=1.0)

    def install_exit_hooks(self) -> None:
        """atexit always; SIGTERM/SIGINT only when nobody else is listening for them."""
        atexit.register(self.stop)
        for sig in (signal.SIGTERM, signal.SIGINT):
            previous = signal.getsignal(sig)
            if previous is not signal.SIG_DFL and previous is not signal.default_int_handler:
                continue  # the app owns this one; its exit path still reaches atexit

            def handler(signum, frame, previous=previous):
                self.stop()
                if previous is signal.default_int_handler:
                    previous(signum, frame)
                else:
                    signal.signal(signum, signal.SIG_DFL)
                    os.kill(os.getpid(), signum)

            signal.signal(sig, handler)


_singleton: Supervisor | None = None
_singleton_lock = threading.Lock()


def supervisor() -> Supervisor:
    """This process's one supervisor: the drawer starts it as often as it likes."""
    global _singleton
    with _singleton_lock:
        if _singleton is None:
            _singleton = Supervisor()
            _singleton.install_exit_hooks()
        return _singleton


def current() -> Supervisor | None:
    """The supervisor this window already started, if any — creating nothing."""
    return _singleton


def reset() -> None:
    """Forget the cached supervisor (tests; a real window is a fresh process anyway)."""
    global _singleton
    with _singleton_lock:
        _singleton = None
