"""`ComputePanel`: live hardware, latency, KV cache, power, and usage dashboard (`tanukura-tui`).

This module is only the model. A live reading arrives through `push`; the panel keeps a short
in-memory ring buffer of recent SM, VRAM, and token-by-token ITL samples so sparklines and cadence
rails move in real time. Drawing lives in `compute_view`. Nothing here touches hardware, so the
same code draws a real box or a fake.
"""

from __future__ import annotations

import time
from collections import deque
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import TYPE_CHECKING

from tanukura_tui.compute_view import render_panel

if TYPE_CHECKING:
    from tanukura_tui.console_deck import ConsoleDeckState

ComputeSource = Callable[[], "ComputeSample | None"]

__all__ = [
    "ComputeDevice",
    "ComputePanel",
    "ComputeSample",
    "ComputeSource",
    "ComputeView",
    "DiskVolume",
    "clamp_percent",
]


def _clamp(value: float, low: float, high: float) -> float:
    return max(low, min(high, float(value)))


def clamp_percent(value: float) -> float:
    """Clamp a percentage into `0..100`; live counters and ingested rollups both arrive unsorted."""
    return _clamp(value, 0.0, 100.0)


@dataclass(frozen=True)
class ComputeDevice:
    """One accelerator's reading, in the units a dashboard needs.

    Every field is optional so a host can push only what it can see — an `nvidia-smi` poll fills
    most of it, a remote node might only know its VRAM — and the drawer sheds the parts it does
    not have instead of printing zeroes.
    """

    name: str
    vram_used_gb: float = 0.0
    vram_total_gb: float = 0.0
    bandwidth_pct: float = 0.0
    sm_pct: float = 0.0
    fabric_pct: float = 0.0
    power_w: float = 0.0
    power_cap_w: float = 0.0
    temp_c: float | None = None
    hotspot_c: float | None = None
    throttled: bool = False
    remote: bool = False
    rps: float = 0.0
    ttft_ms: float = 0.0
    ttft_p95_ms: float = 0.0
    ttft_p99_ms: float = 0.0
    ttft_last_ms: float = 0.0
    ttft_buckets: tuple[tuple[float, float], ...] = ()
    inter_token_ms: float = 0.0
    queue_depth: int = 0
    kv_cache_pct: float = 0.0
    evictions: int = 0
    preemptions: int = 0
    errors: int = 0
    oom_kills: int = 0
    group: str = ""
    tp_rank: str = ""
    model: str = ""
    running_requests: int = 0
    itl_samples_ms: tuple[float, ...] = ()
    tps: float = 0.0
    avg_tps: float = 0.0
    prefill_tps: float = 0.0
    decode_tps: float = 0.0

    def __post_init__(self) -> None:
        for field in ("bandwidth_pct", "sm_pct", "fabric_pct", "kv_cache_pct"):
            object.__setattr__(self, field, clamp_percent(getattr(self, field)))
        for field in (
            "vram_used_gb",
            "vram_total_gb",
            "power_w",
            "power_cap_w",
            "rps",
            "ttft_ms",
            "ttft_p95_ms",
            "ttft_p99_ms",
            "ttft_last_ms",
            "inter_token_ms",
            "tps",
            "avg_tps",
            "prefill_tps",
            "decode_tps",
        ):
            object.__setattr__(self, field, max(0.0, float(getattr(self, field))))
        for field in ("queue_depth", "running_requests", "evictions", "preemptions", "errors", "oom_kills"):
            object.__setattr__(self, field, max(0, int(getattr(self, field))))
        object.__setattr__(
            self,
            "ttft_buckets",
            tuple((float(le), max(0.0, float(cnt))) for le, cnt in self.ttft_buckets),
        )
        object.__setattr__(
            self,
            "itl_samples_ms",
            tuple(max(0.0, float(v)) for v in self.itl_samples_ms if float(v) > 0.0),
        )

    @property
    def vram_ratio(self) -> float:
        if self.vram_total_gb <= 0:
            return 0.0
        return _clamp(self.vram_used_gb / self.vram_total_gb, 0.0, 1.0)

    @property
    def power_ratio(self) -> float:
        if self.power_cap_w <= 0:
            return 0.0
        return _clamp(self.power_w / self.power_cap_w, 0.0, 1.0)

    @property
    def vram_label(self) -> str:
        """`12.4/24G` (or `105/121G` at >=100G) when total is known, `12.4G` when only usage is."""
        if self.vram_total_gb > 0:
            used_fmt = f"{self.vram_used_gb:.0f}" if self.vram_used_gb >= 100.0 else f"{self.vram_used_gb:.1f}"
            return f"{used_fmt}/{self.vram_total_gb:.0f}G"
        if self.vram_used_gb > 0:
            return f"{self.vram_used_gb:.1f}G"
        return ""

    @property
    def temp_label(self) -> str:
        if self.temp_c is None:
            return ""
        if self.hotspot_c is None:
            return f"{self.temp_c:.0f}°"
        return f"{self.temp_c:.0f}/{self.hotspot_c:.0f}°"

    @property
    def throttle_label(self) -> str:
        """The throttle flag as one glyph: a thermal or power cap is the reason a device is slow."""
        return "⚡" if self.throttled else ""


@dataclass(frozen=True)
class DiskVolume:
    """One host storage volume / model vault reading (pure data model, zero hardware I/O)."""

    mount: str
    label: str = ""
    path: str = ""
    used_gb: float = 0.0
    free_gb: float = 0.0
    total_gb: float = 0.0
    model_vault: bool = False

    def __post_init__(self) -> None:
        object.__setattr__(self, "mount", str(self.mount or "").strip())
        object.__setattr__(self, "label", str(self.label or "").strip())
        object.__setattr__(self, "path", str(self.path or "").strip())
        used = max(0.0, float(self.used_gb or 0.0))
        free = max(0.0, float(self.free_gb or 0.0))
        total = max(0.0, float(self.total_gb or 0.0))
        if total <= 0.0 and (used > 0.0 or free > 0.0):
            total = used + free
        object.__setattr__(self, "used_gb", used)
        object.__setattr__(self, "free_gb", free)
        object.__setattr__(self, "total_gb", total)
        object.__setattr__(self, "model_vault", bool(self.model_vault))

    @property
    def used_ratio(self) -> float:
        if self.total_gb <= 0.0:
            return 0.0
        return _clamp(self.used_gb / self.total_gb, 0.0, 1.0)

    @property
    def used_pct(self) -> float:
        return self.used_ratio * 100.0

    @property
    def free_label(self) -> str:
        if self.free_gb >= 1024.0:
            return f"{self.free_gb / 1024.0:.2f}T free"
        if self.free_gb >= 100.0:
            return f"{self.free_gb:.0f}G free"
        return f"{self.free_gb:.1f}G free"

    def fits(self, required_gb: float, *, headroom_gb: float = 2.0) -> bool:
        """True when this volume can safely hold `required_gb` plus `headroom_gb` safety buffer."""
        return self.free_gb >= max(0.0, float(required_gb)) + max(0.0, float(headroom_gb))


@dataclass(frozen=True)
class ComputeSample:
    """One reading of the whole box: its devices plus the service, usage, and spend counters."""

    devices: tuple[ComputeDevice, ...] = ()
    tokens_in: int = 0
    tokens_out: int = 0
    tokens_today: int = 0
    tokens_by_month: tuple[int, ...] = ()
    context_tokens: int = 0
    context_window: int = 0
    cost_today: float = 0.0
    kwh_today: float = 0.0
    error_rate: float = 0.0
    fallback_rate: float = 0.0
    model: str = ""
    activity: str = "ready"
    at: float = 0.0
    itl_samples_ms: tuple[float, ...] = ()
    cart_sparks_tps: float = 0.0
    cart_sparks_avg_tps: float = 0.0
    cart_sparks_prefill_tps: float = 0.0
    cart_sparks_decode_tps: float = 0.0
    cart_sparks_e2e_tps: float = 0.0
    cart_sparks_tpot_ms: float = 0.0
    cart_sparks_in_tok: int = 0
    cart_sparks_out_tok: int = 0
    cart_local_tps: float = 0.0
    cart_local_avg_tps: float = 0.0
    cart_local_prefill_tps: float = 0.0
    cart_local_decode_tps: float = 0.0
    cart_local_e2e_tps: float = 0.0
    cart_local_tpot_ms: float = 0.0
    cart_local_in_tok: int = 0
    cart_local_out_tok: int = 0
    cart_overall_tps: float = 0.0
    cart_overall_prefill_tps: float = 0.0
    cart_overall_decode_tps: float = 0.0
    cart_overall_e2e_tps: float = 0.0
    cart_overall_tpot_ms: float = 0.0
    cart_overall_turns: int = 0
    cart_overall_in_tok: int = 0
    cart_overall_out_tok: int = 0
    cart_sparks_turns: int = 0
    cart_local_turns: int = 0
    disks: tuple[DiskVolume, ...] = ()
    ram_used_gb: float = 0.0
    ram_total_gb: float = 0.0
    cpu_pct: float = 0.0
    sandbox_active: int = 0
    sandbox_ready: bool = False
    repo_map_cached: int = 0
    repo_map_rust: bool = False
    oauth_connected: int = 0

    def __post_init__(self) -> None:
        object.__setattr__(self, "devices", tuple(self.devices))
        object.__setattr__(self, "disks", tuple(self.disks))
        object.__setattr__(self, "tokens_by_month", tuple(int(v) for v in self.tokens_by_month)[:12])
        object.__setattr__(
            self,
            "itl_samples_ms",
            tuple(max(0.0, float(v)) for v in self.itl_samples_ms if float(v) > 0.0),
        )
        for field in (
            "tokens_in",
            "tokens_out",
            "tokens_today",
            "context_tokens",
            "context_window",
            "cart_sparks_turns",
            "cart_local_turns",
            "cart_overall_turns",
            "cart_overall_in_tok",
            "cart_overall_out_tok",
            "cart_sparks_in_tok",
            "cart_sparks_out_tok",
            "cart_local_in_tok",
            "cart_local_out_tok",
        ):
            object.__setattr__(self, field, max(0, int(getattr(self, field))))
        for field in (
            "cost_today",
            "kwh_today",
            "error_rate",
            "fallback_rate",
            "cart_sparks_tps",
            "cart_sparks_avg_tps",
            "cart_sparks_prefill_tps",
            "cart_sparks_decode_tps",
            "cart_sparks_e2e_tps",
            "cart_sparks_tpot_ms",
            "cart_local_tps",
            "cart_local_avg_tps",
            "cart_local_prefill_tps",
            "cart_local_decode_tps",
            "cart_local_e2e_tps",
            "cart_local_tpot_ms",
            "cart_overall_tps",
            "cart_overall_prefill_tps",
            "cart_overall_decode_tps",
            "cart_overall_e2e_tps",
            "cart_overall_tpot_ms",
            "ram_used_gb",
            "ram_total_gb",
        ):
            object.__setattr__(self, field, max(0.0, float(getattr(self, field))))
        object.__setattr__(self, "cpu_pct", clamp_percent(self.cpu_pct))

    @property
    def tokens_used(self) -> int:
        """Today's token count, falling back to the running in/out counters when there is none."""
        return self.tokens_today or (self.tokens_in + self.tokens_out)

    @property
    def context_ratio(self) -> float:
        if self.context_window <= 0:
            return 0.0
        return _clamp(self.context_tokens / self.context_window, 0.0, 1.0)


@dataclass(frozen=True)
class ComputeView:
    """One live frame's worth of panel state, handed to `compute_view.render_panel` to draw."""

    sample: ComputeSample | None
    devices: tuple[ComputeDevice, ...]
    sm_series: Mapping[str, tuple[float, ...]]
    vram_series: Mapping[str, tuple[float, ...]]
    metrics: Mapping[str, float]
    tokens_by_month: tuple[int, ...] = ()
    itl_series: tuple[float, ...] = ()
    scope: str = "daily"
    tps_avg_by_device: Mapping[str, float] = None  # type: ignore[assignment]

    def __post_init__(self) -> None:
        if self.tps_avg_by_device is None:
            object.__setattr__(self, "tps_avg_by_device", {})


class ComputePanel:
    """Live hardware, latency, KV cache, and spend panel backed by short in-memory ring buffers."""

    def __init__(
        self,
        *,
        history: int = 60,
        clock: Callable[[], float] = time.monotonic,
        console_deck: ConsoleDeckState | None = None,
    ) -> None:
        self._history = max(2, int(history))
        self._clock = clock
        self._console_deck = console_deck
        self._sample: ComputeSample | None = None
        self._sm: dict[str, deque[float]] = {}
        self._vram: dict[str, deque[float]] = {}
        self._tps: dict[str, deque[float]] = {}
        self._itl: deque[float] = deque(maxlen=max(16, self._history))
        self._order: list[str] = []
        self._overrides: dict[str, float] = {}

    @property
    def console_deck(self) -> ConsoleDeckState | None:
        return self._console_deck

    def set_console_deck(self, deck: ConsoleDeckState | None) -> None:
        self._console_deck = deck

    # -- input ----------------------------------------------------------------
    def record_itl(self, interval_ms: float) -> None:
        """Append one live token-to-token interval (ms) to the decode cadence ring buffer."""
        value = float(interval_ms)
        if value > 0.0:
            self._itl.append(value)

    def push(self, sample: ComputeSample | None) -> bool:
        """Record a live reading into the in-memory ring buffers; `None` reports "nothing new"."""
        if sample is None:
            return False
        for device in sample.devices:
            if device.name not in self._sm:
                self._sm[device.name] = deque(maxlen=self._history)
                self._vram[device.name] = deque(maxlen=self._history)
                self._tps[device.name] = deque(maxlen=self._history)
                self._order.append(device.name)
            self._sm[device.name].append(device.sm_pct)
            self._vram[device.name].append(device.vram_ratio * 100.0)
            live_tps = device.tps if device.tps > 0.0 else (round(1000.0 / device.inter_token_ms, 1) if device.inter_token_ms > 0.0 else 0.0)
            if live_tps > 0.0:
                self._tps[device.name].append(live_tps)
        if sample.itl_samples_ms:
            self._itl.clear()
            self._itl.extend(sample.itl_samples_ms)
        else:
            dev_samples = next((d.itl_samples_ms for d in sample.devices if d.itl_samples_ms), ())
            if dev_samples:
                self._itl.clear()
                self._itl.extend(dev_samples)
            elif sample.devices:
                peak_itl = max(d.inter_token_ms for d in sample.devices)
                if peak_itl > 0.0:
                    self._itl.append(peak_itl)
        self._sample = sample
        if self._console_deck is not None:
            self._console_deck.sync_live_health(sample)
        return True

    def poll(self, source: ComputeSource | None) -> bool:
        """Pull one reading off a host callable, tolerating a source that is not ready yet."""
        if source is None:
            return False
        try:
            sample = source()
        except Exception:  # a poller that cannot reach the box must not kill the drawer
            return False
        return self.push(sample)

    def ingest(self, _scope: str, metrics: Mapping[str, float]) -> None:
        """Record live numeric overrides (e.g. host-supplied counters), dropping non-numeric values."""
        for key, value in metrics.items():
            try:
                self._overrides[str(key)] = float(value)
            except (TypeError, ValueError):
                continue

    # -- state ----------------------------------------------------------------
    def latest(self) -> ComputeSample | None:
        return self._sample

    def devices(self) -> tuple[ComputeDevice, ...]:
        return self._sample.devices if self._sample is not None else ()

    def series(self, name: str) -> tuple[float, ...]:
        """A device's SM utilisation history, oldest first."""
        return tuple(self._sm.get(name, ()))

    def vram_series(self, name: str) -> tuple[float, ...]:
        """A device's VRAM history, oldest first."""
        return tuple(self._vram.get(name, ()))

    def itl_series(self) -> tuple[float, ...]:
        """Recent token-by-token inter-token intervals in milliseconds, oldest first."""
        return tuple(self._itl)

    def metrics(self) -> dict[str, float]:
        """Current live metrics derived from the latest sample plus any host overrides."""
        values = self._derived()
        values.update(self._overrides)
        return values

    def snapshot(self) -> ComputeView:
        """Freeze the current live state into a `ComputeView`."""
        sm_series = {name: self.series(name) for name in self._order}
        vram_series = {name: self.vram_series(name) for name in self._order}
        tps_avg = {
            name: round(sum(vals) / len(vals), 1)
            for name, vals in self._tps.items()
            if vals
        }
        return ComputeView(
            sample=self._sample,
            devices=self.devices(),
            sm_series=sm_series,
            vram_series=vram_series,
            metrics=self.metrics(),
            tokens_by_month=self._sample.tokens_by_month if self._sample is not None else (),
            itl_series=self.itl_series(),
            tps_avg_by_device=tps_avg,
        )

    def render(self, width: int, height: int) -> list[str]:
        return render_panel(
            self.snapshot(),
            width,
            height,
            now_ts=self._clock(),
            console_deck=self._console_deck,
        )

    def render_at(self, width: int, height: int, origin: tuple[int, int] | None = None) -> list[str]:
        """Render the live Bento boxes (and optional Console Deck + Menu) over the Wagara pattern."""
        return render_panel(
            self.snapshot(),
            width,
            height,
            origin=origin,
            now_ts=self._clock(),
            console_deck=self._console_deck,
        )

    # -- derivation -----------------------------------------------------------
    def _derived(self) -> dict[str, float]:
        if self._sample is None:
            return {}
        values = self._live_values(self._sample)
        if self._itl and values.get("itl", 0.0) <= 0.0:
            values["itl"] = self._itl[-1]
        return values

    @staticmethod
    def _live_values(sample: ComputeSample) -> dict[str, float]:
        values: dict[str, float] = {
            "tokens": float(sample.tokens_used),
            "cost": sample.cost_today,
            "kwh": sample.kwh_today,
            "errors": sample.error_rate,
            "fallback": sample.fallback_rate,
        }
        devices = sample.devices
        if not devices:
            return values
        temps = [device.temp_c for device in devices if device.temp_c is not None]
        values.update(
            {
                "rps": sum(device.rps for device in devices),
                "ttft_p50": max(device.ttft_ms for device in devices),
                "ttft_p95": max(device.ttft_p95_ms for device in devices),
                "ttft_p99": max(device.ttft_p99_ms for device in devices),
                "itl": max(device.inter_token_ms for device in devices),
                "queue": float(sum(device.queue_depth for device in devices)),
                "kv": max(device.kv_cache_pct for device in devices),
                "evictions": float(sum(device.evictions for device in devices)),
                "preemptions": float(sum(device.preemptions for device in devices)),
                "oom": float(sum(device.oom_kills for device in devices)),
                "vram": max(device.vram_ratio * 100.0 for device in devices),
                "bandwidth": max(device.bandwidth_pct for device in devices),
                "sm": max(device.sm_pct for device in devices),
                "fabric": max(device.fabric_pct for device in devices),
                "power": sum(device.power_w for device in devices),
                "throttle": float(sum(1 for device in devices if device.throttled)),
            }
        )
        if temps:
            values["temp"] = max(temps)
        return values

    def _history_values(self) -> dict[str, float]:
        """Average vs. peak from the ring buffer — the shape a single reading cannot show."""
        if not self._order:
            return {}
        sm_avgs = [sum(self._sm[name]) / len(self._sm[name]) for name in self._order if self._sm[name]]
        sm_peaks = [max(self._sm[name]) for name in self._order if self._sm[name]]
        vram_avgs = [sum(self._vram[name]) / len(self._vram[name]) for name in self._order if self._vram[name]]
        vram_peaks = [max(self._vram[name]) for name in self._order if self._vram[name]]
        values: dict[str, float] = {}
        if sm_avgs:
            values["sm_avg"] = max(sm_avgs)
            values["sm_peak"] = max(sm_peaks)
        if vram_avgs:
            values["vram_avg"] = max(vram_avgs)
            values["vram_peak"] = max(vram_peaks)
        return values
