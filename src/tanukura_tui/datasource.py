"""Reactive data plane, bounded ring buffers, background pollers & wakeable scheduler (`tanukura-tui`).

Decouples UI render framerate (~20 FPS Wagara shaders) from potentially slow or failing
I/O probes (HTTP, sockets, SQLite, subprocesses, event streams) using zero-dependency Python stdlib.
"""

from __future__ import annotations

import collections
import concurrent.futures
import heapq
import threading
import time
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass
from typing import Any, Generic, Literal, TypeVar

T = TypeVar("T")

SourceStatus = Literal["loading", "ok", "stale", "error", "paused"]


@dataclass(frozen=True)
class MetricStats:
    """Snapshot statistics computed from a `MetricBuffer`."""

    latest: float
    previous: float
    delta: float
    minimum: float
    maximum: float
    mean: float
    count: int
    revision: int
    values: tuple[float, ...]


class RingBuffer(Generic[T]):
    """Thread-safe bounded ring buffer with monotonic revision tracking."""

    def __init__(self, maxlen: int = 200, initial: Iterable[T] = ()) -> None:
        if maxlen < 1:
            raise ValueError("maxlen must be >= 1")
        self._maxlen = maxlen
        self._lock = threading.Lock()
        self._buf: collections.deque[T] = collections.deque(initial, maxlen=maxlen)
        self._revision: int = 1 if self._buf else 0

    @property
    def maxlen(self) -> int:
        return self._maxlen

    @property
    def revision(self) -> int:
        with self._lock:
            return self._revision

    def __len__(self) -> int:
        with self._lock:
            return len(self._buf)

    def append(self, item: T) -> int:
        with self._lock:
            self._buf.append(item)
            self._revision += 1
            return self._revision

    def extend(self, items: Iterable[T]) -> int:
        with self._lock:
            before = len(self._buf)
            for it in items:
                self._buf.append(it)
            if len(self._buf) != before or before > 0:
                self._revision += 1
            return self._revision

    def clear(self) -> int:
        with self._lock:
            self._buf.clear()
            self._revision += 1
            return self._revision

    def snapshot(self) -> tuple[tuple[T, ...], int]:
        """Return `(immutable_items_tuple, revision)` atomically."""
        with self._lock:
            return tuple(self._buf), self._revision


class MetricBuffer:
    """Thread-safe numeric time-series ring buffer for sparklines, Braille charts & KPI deltas."""

    def __init__(
        self,
        maxlen: int = 120,
        initial: Iterable[float] = (),
        *,
        label: str = "",
        unit: str = "",
    ) -> None:
        if maxlen < 2:
            raise ValueError("MetricBuffer maxlen must be >= 2")
        self.label = label
        self.unit = unit
        self._lock = threading.Lock()
        self._buf: collections.deque[float] = collections.deque((float(v) for v in initial), maxlen=maxlen)
        self._revision: int = 1 if self._buf else 0

    @property
    def revision(self) -> int:
        with self._lock:
            return self._revision

    def record(self, value: float) -> int:
        with self._lock:
            self._buf.append(float(value))
            self._revision += 1
            return self._revision

    def extend(self, values: Iterable[float]) -> int:
        with self._lock:
            for v in values:
                self._buf.append(float(v))
            self._revision += 1
            return self._revision

    def clear(self) -> int:
        with self._lock:
            self._buf.clear()
            self._revision += 1
            return self._revision

    def stats(self) -> MetricStats:
        """Compute atomic `MetricStats` snapshot."""
        with self._lock:
            vals = tuple(self._buf)
            rev = self._revision
        if not vals:
            return MetricStats(0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0, rev, ())
        latest = vals[-1]
        prev = vals[-2] if len(vals) >= 2 else latest
        return MetricStats(
            latest=latest,
            previous=prev,
            delta=latest - prev,
            minimum=min(vals),
            maximum=max(vals),
            mean=sum(vals) / len(vals),
            count=len(vals),
            revision=rev,
            values=vals,
        )


@dataclass(frozen=True)
class DataSnapshot(Generic[T]):
    """Immutable point-in-time read of a `DataSource`."""

    source_id: str
    value: T | None
    revision: int = 0
    updated_at: float = 0.0
    latency_ms: float = 0.0
    status: SourceStatus = "loading"
    error: str | None = None


class DataSource(Generic[T]):
    """Base reactive data source observable by `DashboardScheduler` and dashboard widgets."""

    def __init__(self, source_id: str, *, clock: Callable[[], float] = time.monotonic) -> None:
        self.id = source_id
        self._clock = clock
        self._lock = threading.Lock()
        self._listeners: list[Callable[[str], None]] = []

    def add_listener(self, callback: Callable[[str], None]) -> None:
        with self._lock:
            if callback not in self._listeners:
                self._listeners.append(callback)

    def remove_listener(self, callback: Callable[[str], None]) -> None:
        with self._lock:
            if callback in self._listeners:
                self._listeners.remove(callback)

    def _notify_listeners(self) -> None:
        with self._lock:
            listeners = list(self._listeners)
        for cb in listeners:
            try:
                cb(self.id)
            except Exception:
                pass

    def snapshot(self) -> DataSnapshot[T]:
        raise NotImplementedError


class PushSource(DataSource[T]):
    """Thread-safe push data source for event streams, async callbacks, or shared state."""

    def __init__(
        self,
        source_id: str,
        initial: T | None = None,
        *,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        super().__init__(source_id, clock=clock)
        now = clock() if initial is not None else 0.0
        self._snap: DataSnapshot[T] = DataSnapshot(
            source_id=source_id,
            value=initial,
            revision=1 if initial is not None else 0,
            updated_at=now,
            latency_ms=0.0,
            status="ok" if initial is not None else "loading",
        )

    def publish(self, value: T) -> DataSnapshot[T]:
        """Publish a new value and wake any attached dashboard scheduler."""
        ts = self._clock()
        with self._lock:
            nxt = DataSnapshot(
                source_id=self.id,
                value=value,
                revision=self._snap.revision + 1,
                updated_at=ts,
                latency_ms=0.0,
                status="ok",
                error=None,
            )
            self._snap = nxt
        self._notify_listeners()
        return nxt

    def update(self, mutator: Callable[[T | None], T]) -> DataSnapshot[T]:
        """Atomically transform the current value and publish the result."""
        ts = self._clock()
        with self._lock:
            new_val = mutator(self._snap.value)
            nxt = DataSnapshot(
                source_id=self.id,
                value=new_val,
                revision=self._snap.revision + 1,
                updated_at=ts,
                latency_ms=0.0,
                status="ok",
                error=None,
            )
            self._snap = nxt
        self._notify_listeners()
        return nxt

    def mark_error(self, error_message: str) -> DataSnapshot[T]:
        with self._lock:
            nxt = DataSnapshot(
                source_id=self.id,
                value=self._snap.value,
                revision=self._snap.revision + 1,
                updated_at=self._snap.updated_at,
                latency_ms=self._snap.latency_ms,
                status="error",
                error=error_message,
            )
            self._snap = nxt
        self._notify_listeners()
        return nxt

    def snapshot(self) -> DataSnapshot[T]:
        with self._lock:
            return self._snap


class PollingSource(DataSource[T]):
    """Periodic pull `DataSource` with error isolation, stale detection & last-known-good retention."""

    def __init__(
        self,
        source_id: str,
        fetch_fn: Callable[[], T],
        *,
        interval_s: float = 2.0,
        stale_after_s: float | None = None,
        initial: T | None = None,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        super().__init__(source_id, clock=clock)
        self._fetch_fn = fetch_fn
        self.interval_s = max(0.1, float(interval_s))
        self.stale_after_s = float(stale_after_s) if stale_after_s is not None else max(self.interval_s * 2.5, 3.0)
        now = clock() if initial is not None else 0.0
        self._snap: DataSnapshot[T] = DataSnapshot(
            source_id=source_id,
            value=initial,
            revision=1 if initial is not None else 0,
            updated_at=now,
            latency_ms=0.0,
            status="ok" if initial is not None else "loading",
        )
        self._in_flight = False

    @property
    def in_flight(self) -> bool:
        with self._lock:
            return self._in_flight

    def poll_now(self) -> DataSnapshot[T]:
        """Execute `fetch_fn()` once (isolating any exception) and update the cached snapshot."""
        with self._lock:
            if self._in_flight:
                return self._snap
            self._in_flight = True

        t0 = self._clock()
        try:
            val = self._fetch_fn()
            t1 = self._clock()
            elapsed_ms = max(0.0, (t1 - t0) * 1000.0)
            with self._lock:
                nxt = DataSnapshot(
                    source_id=self.id,
                    value=val,
                    revision=self._snap.revision + 1,
                    updated_at=t1,
                    latency_ms=round(elapsed_ms, 2),
                    status="ok",
                    error=None,
                )
                self._snap = nxt
                self._in_flight = False
        except Exception as exc:
            t1 = self._clock()
            elapsed_ms = max(0.0, (t1 - t0) * 1000.0)
            with self._lock:
                nxt = DataSnapshot(
                    source_id=self.id,
                    value=self._snap.value,
                    revision=self._snap.revision + 1,
                    updated_at=self._snap.updated_at,
                    latency_ms=round(elapsed_ms, 2),
                    status="error",
                    error=f"{type(exc).__name__}: {exc}",
                )
                self._snap = nxt
                self._in_flight = False

        self._notify_listeners()
        return nxt

    def snapshot(self) -> DataSnapshot[T]:
        now = self._clock()
        with self._lock:
            snap = self._snap
        if snap.status == "ok" and snap.updated_at > 0.0 and (now - snap.updated_at) > self.stale_after_s:
            return DataSnapshot(
                source_id=snap.source_id,
                value=snap.value,
                revision=snap.revision,
                updated_at=snap.updated_at,
                latency_ms=snap.latency_ms,
                status="stale",
                error=snap.error,
            )
        return snap


class DashboardScheduler:
    """Coalescing timer-heap & background worker pool for `PollingSource` and `PushSource` feeds."""

    def __init__(
        self,
        sources: Sequence[DataSource[Any]] = (),
        *,
        max_workers: int = 4,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._clock = clock
        self._max_workers = max(1, max_workers)
        self._sources: dict[str, DataSource[Any]] = {}
        self._heap: list[tuple[float, int, str]] = []
        self._seq = 0
        self._lock = threading.Lock()
        self._wake_event = threading.Event()
        self._pool: concurrent.futures.ThreadPoolExecutor | None = None
        self._paused = False
        self._running = False

        for src in sources:
            self.register(src)

    @property
    def paused(self) -> bool:
        return self._paused

    @property
    def sources(self) -> dict[str, DataSource[Any]]:
        return dict(self._sources)

    def register(self, source: DataSource[Any]) -> None:
        with self._lock:
            if source.id in self._sources:
                return
            self._sources[source.id] = source
            source.add_listener(self._on_source_updated)
            if isinstance(source, PollingSource):
                self._seq += 1
                heapq.heappush(self._heap, (self._clock(), self._seq, source.id))

    def _on_source_updated(self, _source_id: str) -> None:
        self._wake_event.set()

    def start(self, *, prime_synchronously: bool = False) -> None:
        with self._lock:
            if self._running:
                return
            self._running = True
            self._pool = concurrent.futures.ThreadPoolExecutor(
                max_workers=self._max_workers,
                thread_name_prefix="tanukura-dash-poll",
            )
        if prime_synchronously:
            self.prime_all()
        else:
            self.tick()

    def stop(self) -> None:
        with self._lock:
            self._running = False
            pool = self._pool
            self._pool = None
        if pool is not None:
            pool.shutdown(wait=False, cancel_futures=True)
        self._wake_event.set()

    def set_paused(self, paused: bool) -> None:
        self._paused = bool(paused)
        if not self._paused:
            self.refresh_all()
        self._wake_event.set()

    def prime_all(self) -> None:
        """Synchronously poll all `PollingSource`s that are still in `loading` state (ideal for snapshots/tests)."""
        now = self._clock()
        for src in list(self._sources.values()):
            if isinstance(src, PollingSource) and src.snapshot().status == "loading":
                src.poll_now()
        with self._lock:
            self._heap.clear()
            for src in self._sources.values():
                if isinstance(src, PollingSource):
                    self._seq += 1
                    heapq.heappush(self._heap, (now + src.interval_s, self._seq, src.id))

    def refresh_all(self) -> None:
        """Schedule immediate background refresh for all registered `PollingSource`s."""
        now = self._clock()
        with self._lock:
            self._heap.clear()
            for src in self._sources.values():
                if isinstance(src, PollingSource):
                    self._seq += 1
                    heapq.heappush(self._heap, (now, self._seq, src.id))
        self.tick(now)

    def tick(self, now: float | None = None) -> int:
        """Dispatch any due `PollingSource` tasks onto the worker pool; returns count dispatched."""
        if self._paused:
            return 0
        ts = self._clock() if now is None else now
        dispatched = 0
        with self._lock:
            pool = self._pool
            if not self._running or pool is None:
                return 0
            while self._heap and self._heap[0][0] <= ts:
                _due, _s, sid = heapq.heappop(self._heap)
                src = self._sources.get(sid)
                if not isinstance(src, PollingSource):
                    continue
                self._seq += 1
                heapq.heappush(self._heap, (ts + src.interval_s, self._seq, sid))
                if not src.in_flight:
                    try:
                        pool.submit(src.poll_now)
                        dispatched += 1
                    except RuntimeError:
                        break
        return dispatched

    def next_deadline_delay(self, default_max: float = 0.25) -> float:
        """Return seconds until the next scheduled poll (`0.0 .. default_max`)."""
        if self._paused:
            return default_max
        now = self._clock()
        with self._lock:
            if not self._heap:
                return default_max
            due = self._heap[0][0]
        return max(0.0, min(default_max, due - now))

    def consume_wakeup(self) -> bool:
        """Return `True` and clear the wakeup flag if any data source updated since last check."""
        if self._wake_event.is_set():
            self._wake_event.clear()
            return True
        return False

    def combined_revision(self) -> int:
        """Sum of all source revisions + pause bit (cheap dirty-check token)."""
        total = 1 if self._paused else 0
        for src in self._sources.values():
            total += src.snapshot().revision * 2
        return total
