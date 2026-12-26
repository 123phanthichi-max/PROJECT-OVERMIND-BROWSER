"""Cognitive support primitives: perception, bounded memory, prediction and evaluation.

These components produce observations and proposals only. They never execute browser actions.
"""
from __future__ import annotations

import hashlib
import re
import threading
import time
from collections import Counter, deque
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any, Callable, Mapping

_SECRET_PATTERNS = (
    re.compile(r"(?i)(api[_-]?key|token|password|secret)\\s*[:=]\\s*[^\\s,;]+"),
    re.compile(r"(?i)bearer\\s+[a-z0-9._~+/-]+=*"),
)


def _safe_summary(value: str, limit: int = 240) -> str:
    text = str(value)[:limit]
    for pattern in _SECRET_PATTERNS:
        text = pattern.sub("[redacted]", text)
    return text


@dataclass(frozen=True, slots=True)
class PerformanceSnapshot:
    counters: Mapping[str, int]
    latency_ms: Mapping[str, Mapping[str, float]]
    token_totals: Mapping[str, int]
    updated_at: float


class PerformanceMonitor:
    """Thread-safe rolling telemetry with bounded sample storage."""

    def __init__(self, *, sample_limit: int = 256) -> None:
        if sample_limit < 1:
            raise ValueError("sample_limit must be positive")
        self._lock = threading.RLock()
        self._limit = sample_limit
        self._counters: Counter[str] = Counter()
        self._latencies: dict[str, deque[float]] = {}
        self._tokens: Counter[str] = Counter()
        self._updated_at = time.time()

    def increment(self, name: str, amount: int = 1) -> None:
        if not name or amount < 0:
            raise ValueError("Counter name is required and amount cannot be negative")
        with self._lock:
            self._counters[name] += amount
            self._updated_at = time.time()

    def observe_latency(self, name: str, elapsed_ms: float) -> None:
        if not name or elapsed_ms < 0:
            raise ValueError("Latency name is required and elapsed_ms cannot be negative")
        with self._lock:
            samples = self._latencies.setdefault(name, deque(maxlen=self._limit))
            samples.append(float(elapsed_ms))
            self._counters[f"{name}_samples"] += 1
            self._updated_at = time.time()

    def add_tokens(self, *, input_tokens: int = 0, output_tokens: int = 0) -> None:
        if min(input_tokens, output_tokens) < 0:
            raise ValueError("Token counts cannot be negative")
        with self._lock:
            self._tokens["input"] += input_tokens
            self._tokens["output"] += output_tokens
            self._updated_at = time.time()

    def snapshot(self) -> PerformanceSnapshot:
        with self._lock:
            latency: dict[str, dict[str, float]] = {}
            for name, values in self._latencies.items():
                ordered = sorted(values)
                if not ordered:
                    continue
                latency[name] = {
                    "last": round(values[-1], 2),
                    "avg": round(sum(ordered) / len(ordered), 2),
                    "p50": round(ordered[(len(ordered) - 1) // 2], 2),
                    "p95": round(ordered[min(len(ordered) - 1, int(len(ordered) * .95))], 2),
                    "samples": float(len(ordered)),
                }
            return PerformanceSnapshot(
                counters=dict(self._counters), latency_ms=latency,
                token_totals=dict(self._tokens), updated_at=self._updated_at,
            )

    def as_dict(self) -> dict[str, Any]:
        item = self.snapshot()
        return {
            "counters": dict(item.counters),
            "latency_ms": {key: dict(value) for key, value in item.latency_ms.items()},
            "tokens": dict(item.token_totals),
            "updated_at": item.updated_at,
        }


@dataclass(frozen=True, slots=True)
class Reaction:
    changed: bool
    priority: str
    reason: str
    fingerprint: str


class VisualReactionEngine:
    """Cheap frame/page change detector; it does not call a model or act."""

    _URGENT = ("access denied", "application error", "page crashed", "verification required")
    _LOADING = ("loading...", "please wait", "just a moment")

    def __init__(self, *, cooldown_ms: int = 180, stable_threshold: int = 2) -> None:
        if cooldown_ms < 0 or stable_threshold < 1:
            raise ValueError("Invalid reaction thresholds")
        self.cooldown = cooldown_ms / 1000
        self.stable_threshold = stable_threshold
        self._last_fingerprint = ""
        self._last_emit = 0.0
        self._stable_count = 0
        self._observations = 0
        self._changes = 0
        self._urgent = 0
        self._emitted = 0

    def observe(self, snapshot: Any, frame: bytes | None = None) -> Reaction:
        title = str(getattr(snapshot, "title", ""))
        url = str(getattr(snapshot, "url", ""))
        dom = str(getattr(snapshot, "dom_fingerprint", ""))
        text = str(getattr(snapshot, "page_text", ""))[:4000].lower()
        frame_hash = hashlib.sha256(frame).hexdigest() if frame else ""
        fingerprint = hashlib.sha256("\\0".join((url, title, dom, frame_hash)).encode()).hexdigest()
        urgent = any(marker in text for marker in self._URGENT)
        loading = any(marker in text for marker in self._LOADING)
        changed = fingerprint != self._last_fingerprint
        self._observations += 1
        if changed:
            self._changes += 1
        if urgent:
            self._urgent += 1
        self._stable_count = 0 if changed else self._stable_count + 1
        self._last_fingerprint = fingerprint
        now = time.monotonic()
        if urgent:
            priority, reason = "urgent", "A high-priority page state was detected."
        elif loading:
            priority, reason = "normal", "The page appears to be loading."
        elif changed:
            priority, reason = "normal", "The visual or DOM fingerprint changed."
        elif self._stable_count >= self.stable_threshold:
            priority, reason = "low", "The page has remained stable."
        else:
            priority, reason = "low", "No meaningful change detected."
        emit = urgent or (changed and now - self._last_emit >= self.cooldown)
        if emit:
            self._last_emit = now
            self._emitted += 1
        return Reaction(emit, priority, reason, fingerprint)

    def stats(self) -> dict[str, int]:
        """Return bounded counters for local perception diagnostics."""
        return {
            "observations": self._observations,
            "changes": self._changes,
            "urgent": self._urgent,
            "emitted": self._emitted,
            "stable_observations": self._observations - self._changes,
        }

    def reset(self) -> None:
        """Reset the fingerprint and counters between independent sessions."""
        self._last_fingerprint = ""
        self._last_emit = 0.0
        self._stable_count = 0
        self._observations = 0
        self._changes = 0
        self._urgent = 0
        self._emitted = 0


@dataclass(frozen=True, slots=True)
class Prediction:
    action: str
    target: str
    confidence: float
    evidence_count: int
    requires_model_confirmation: bool = True


class ActionPredictor:
    """Learns simple state-to-action frequencies; suggestions are never auto-run."""

    def __init__(self, *, history_limit: int = 512, minimum_confidence: float = 0.65) -> None:
        if history_limit < 1 or not 0 < minimum_confidence <= 1:
            raise ValueError("Invalid predictor settings")
        self._history: deque[tuple[str, str, str, bool]] = deque(maxlen=history_limit)
        self.minimum_confidence = minimum_confidence

    def record(self, state: str, action: str, target: str, *, verified: bool) -> None:
        if not state or not action:
            raise ValueError("state and action are required")
        self._history.append((state[:128], action[:64], target[:256], bool(verified)))

    def predict(self, state: str) -> Prediction | None:
        candidates = [(action, target, verified) for seen, action, target, verified in self._history
                      if seen == state[:128] and verified]
        if len(candidates) < 2:
            return None
        counts = Counter((action, target) for action, target, _ in candidates)
        (action, target), count = counts.most_common(1)[0]
        confidence = count / len(candidates)
        if confidence < self.minimum_confidence:
            return None
        return Prediction(action, target, confidence, len(candidates), True)


@dataclass(frozen=True, slots=True)
class MemoryEvent:
    kind: str
    summary: str
    fingerprint: str
    created_at: float


class VisualMemory:
    """Bounded short-term event memory; stores summaries and hashes, not raw screenshots."""

    def __init__(self, *, capacity: int = 128, ttl_seconds: int = 3600) -> None:
        if capacity < 1 or ttl_seconds < 1:
            raise ValueError("capacity and ttl_seconds must be positive")
        self._events: deque[MemoryEvent] = deque(maxlen=capacity)
        self.ttl = ttl_seconds
        self._lock = threading.RLock()

    def remember(self, kind: str, summary: str, fingerprint: str = "") -> MemoryEvent:
        event = MemoryEvent(_safe_summary(kind, 48), _safe_summary(summary),
                            fingerprint[:128], time.time())
        with self._lock:
            self._prune()
            self._events.append(event)
        return event

    def _prune(self) -> None:
        cutoff = time.time() - self.ttl
        while self._events and self._events[0].created_at < cutoff:
            self._events.popleft()

    def recent(self, limit: int = 20) -> tuple[MemoryEvent, ...]:
        if limit < 1:
            return ()
        with self._lock:
            self._prune()
            return tuple(list(self._events)[-min(limit, 100):])

    def clear(self) -> None:
        with self._lock:
            self._events.clear()


class AgentRole(StrEnum):
    OBSERVER = "observer"
    PLANNER = "planner"
    CRITIC = "critic"


@dataclass(frozen=True, slots=True)
class RoleOutput:
    role: AgentRole
    summary: str
    proposals: tuple[Mapping[str, Any], ...] = ()


RoleHandler = Callable[[str, Mapping[str, Any]], RoleOutput]


class MultiAgentCoordinator:
    """Runs bounded analysis roles in parallel; proposals require a separate executor."""

    def __init__(self, handlers: Mapping[AgentRole, RoleHandler], *, max_workers: int = 3) -> None:
        if not handlers or max_workers < 1 or max_workers > 3:
            raise ValueError("Provide handlers and max_workers between 1 and 3")
        self.handlers = dict(handlers)
        self.max_workers = max_workers

    def analyze(self, task: str, observation: Mapping[str, Any]) -> tuple[RoleOutput, ...]:
        if not task.strip():
            raise ValueError("task cannot be empty")
        results: list[RoleOutput] = []
        with ThreadPoolExecutor(max_workers=min(self.max_workers, len(self.handlers))) as pool:
            futures = {pool.submit(handler, task, observation): role
                       for role, handler in self.handlers.items()}
            for future in as_completed(futures):
                role = futures[future]
                try:
                    output = future.result()
                    if output.role is not role:
                        raise ValueError("Role handler returned a mismatched role")
                    results.append(output)
                except Exception as exc:
                    results.append(RoleOutput(role, f"role_failed: {type(exc).__name__}"))
        return tuple(sorted(results, key=lambda item: item.role.value))


@dataclass(frozen=True, slots=True)
class Evaluation:
    status: str
    verified: bool
    reason: str


class SelfEvaluator:
    """Evaluates receipts conservatively; never upgrades unverified effects to success."""

    @staticmethod
    def evaluate(receipt: Any, after_observation: Any | None = None) -> Evaluation:
        status = str(getattr(getattr(receipt, "status", None), "value",
                             getattr(receipt, "status", "unknown")))
        verified = bool(getattr(receipt, "effect_verified", False) and
                        getattr(receipt, "action_completed", False))
        if verified:
            return Evaluation("success", True, "The browser receipt explicitly verifies the effect.")
        if status in {"failed", "blocked"}:
            return Evaluation(status, False, str(getattr(receipt, "reason", "") or status))
        if after_observation is not None:
            return Evaluation("needs_review", False,
                              "A follow-up observation exists, but no task-specific postcondition verified the effect.")
        return Evaluation("unverified", False, "The action ran without a verified postcondition.")


class FramePerceptionLoop:
    """Consumes fresh browser frames independently of model turns.

    This loop only fingerprints frames and records bounded counters. It never
    calls a model, reads page text, or dispatches browser actions.
    """

    def __init__(self, worker: Any, monitor: PerformanceMonitor, *,
                 max_frame_age_ms: float = 500.0, wait_timeout: float = 0.25) -> None:
        if max_frame_age_ms < 0 or wait_timeout <= 0:
            raise ValueError("Invalid frame perception limits")
        self.worker = worker
        self.monitor = monitor
        self.max_frame_age_ms = max_frame_age_ms
        self.wait_timeout = wait_timeout
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._engine = VisualReactionEngine(cooldown_ms=0)

    def start(self) -> None:
        if self._thread and self._thread.is_alive():
            return
        self._stop.clear()
        self._engine.reset()
        self._thread = threading.Thread(
            target=self._run, name="overmind-frame-perception", daemon=True,
        )
        self._thread.start()

    def stop(self, timeout: float = 1.0) -> None:
        self._stop.set()
        if self._thread:
            self._thread.join(timeout=max(0.0, timeout))

    def _run(self) -> None:
        try:
            _, sequence, _ = self.worker.latest_frame()
            sequence = max(0, int(sequence) - 1)
            snapshot = type("FrameOnlySnapshot", (), {
                "url": "", "title": "", "dom_fingerprint": "", "page_text": "",
            })()
            while not self._stop.is_set():
                item = self.worker.wait_for_frame(sequence, timeout=self.wait_timeout)
                if item is None:
                    continue
                sequence, frame, captured_at = item
                age_ms = max(0.0, (time.monotonic() - captured_at) * 1000)
                if age_ms > self.max_frame_age_ms:
                    self.monitor.increment("perception_frame_stale")
                    continue
                reaction = self._engine.observe(snapshot, frame)
                self.monitor.increment("perception_frames")
                if reaction.changed:
                    self.monitor.increment("perception_frame_changes")
        except Exception:
            self.monitor.increment("perception_loop_errors")
