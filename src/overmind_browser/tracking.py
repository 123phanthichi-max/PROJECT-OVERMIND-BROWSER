"""Optional local point-feature tracking between semantic vision observations.

The tracker uses small grayscale templates around model-estimated entity centers.
It is deliberately bounded and observational: tracks are approximate, unverified,
and never authorize or execute browser actions.
"""
from __future__ import annotations

from dataclasses import dataclass
from io import BytesIO
import math
import threading
import time
from typing import Any


@dataclass(frozen=True, slots=True)
class TrackedEntity:
    label: str
    category: str
    x: float
    y: float
    confidence: float
    age_ms: float
    frames_since_anchor: int


@dataclass(frozen=True, slots=True)
class TrackedVisualState:
    scene_summary: str
    entities: tuple[TrackedEntity, ...]
    anchored_at: float
    observed_at: float
    frames_since_anchor: int
    is_verified: bool = False
    source: str = "local_template_tracking"

    def as_dict(self) -> dict[str, Any]:
        return {
            "scene_summary": self.scene_summary,
            "entities": [
                {
                    "label": item.label,
                    "category": item.category,
                    "x": item.x,
                    "y": item.y,
                    "confidence": item.confidence,
                    "age_ms": item.age_ms,
                    "frames_since_anchor": item.frames_since_anchor,
                }
                for item in self.entities
            ],
            "anchored_at": self.anchored_at,
            "observed_at": self.observed_at,
            "frames_since_anchor": self.frames_since_anchor,
            "is_verified": False,
            "source": self.source,
        }


@dataclass(slots=True)
class _Track:
    label: str
    category: str
    anchor_x: int
    anchor_y: int
    x: int
    y: int
    template: tuple[int, ...]
    anchor_confidence: float
    confidence: float


class VisualEntityTracker:
    """Track a few seeded screen points with bounded local template matching.

    Pillow is an optional runtime dependency. Without it, seed() returns False
    and the rest of OVERMIND continues normally. A fresh semantic VisualState
    must periodically re-anchor the tracker; this class never detects entities.
    """

    def __init__(
        self,
        *,
        patch_size: int = 9,
        search_radius_px: int = 18,
        search_step_px: int = 2,
        max_frame_age_ms: float = 350.0,
        max_track_age_ms: float = 2400.0,
        max_drift_px: float = 48.0,
        min_template_score: float = 0.90,
        min_entity_confidence: float = 0.80,
        max_entities: int = 8,
        max_frames: int = 16,
    ) -> None:
        if patch_size < 5 or patch_size % 2 == 0:
            raise ValueError("patch_size must be an odd integer >= 5")
        if search_radius_px < 1 or search_step_px < 1:
            raise ValueError("Search limits must be positive")
        if min(max_frame_age_ms, max_track_age_ms, max_drift_px) <= 0:
            raise ValueError("Age and drift limits must be positive")
        if not 0 < min_template_score <= 1 or not 0 < min_entity_confidence <= 1:
            raise ValueError("Confidence thresholds must be in (0, 1]")
        if not 1 <= max_entities <= 16 or max_frames < 1:
            raise ValueError("Entity and frame limits are invalid")
        self.patch_size = patch_size
        self.radius = patch_size // 2
        self.search_radius_px = search_radius_px
        self.search_step_px = search_step_px
        self.max_frame_age_ms = max_frame_age_ms
        self.max_track_age_ms = max_track_age_ms
        self.max_drift_px = max_drift_px
        self.min_template_score = min_template_score
        self.min_entity_confidence = min_entity_confidence
        self.max_entities = max_entities
        self.max_frames = max_frames
        self._lock = threading.RLock()
        self._tracks: list[_Track] = []
        self._size: tuple[int, int] | None = None
        self._scene_summary = ""
        self._anchored_at = 0.0
        self._last_frame_at = 0.0
        self._frames = 0
        self._last_state: TrackedVisualState | None = None
        self._stats = {
            "seeds": 0,
            "updates": 0,
            "stale_frames": 0,
            "lost_tracks": 0,
            "disabled": 0,
        }

    @staticmethod
    def _decode(frame: bytes):
        try:
            from PIL import Image
        except ImportError:
            return None
        try:
            with Image.open(BytesIO(frame)) as image:
                return image.convert("L").copy()
        except Exception:
            return None

    def _crop(self, pixels: Any, cx: int, cy: int, width: int, height: int) -> tuple[int, ...] | None:
        r = self.radius
        if cx - r < 0 or cy - r < 0 or cx + r >= width or cy + r >= height:
            return None
        return tuple(int(pixels[x, y])
                     for y in range(cy - r, cy + r + 1)
                     for x in range(cx - r, cx + r + 1))

    @staticmethod
    def _score(template: tuple[int, ...], candidate: tuple[int, ...]) -> float:
        mean_a = sum(template) / len(template)
        mean_b = sum(candidate) / len(candidate)
        centered_a = [value - mean_a for value in template]
        centered_b = [value - mean_b for value in candidate]
        var_a = sum(value * value for value in centered_a)
        var_b = sum(value * value for value in centered_b)
        if var_a < 1e-6 or var_b < 1e-6:
            error = sum(abs(a - b) for a, b in zip(template, candidate)) / len(template)
            return max(0.0, 1.0 - error / 255.0)
        covariance = sum(a * b for a, b in zip(centered_a, centered_b))
        return max(0.0, min(1.0, (covariance / math.sqrt(var_a * var_b) + 1.0) / 2.0))

    def _find(self, pixels: Any, track: _Track, width: int, height: int) -> tuple[int, int, float] | None:
        best: tuple[int, int, float] | None = None
        radius = self.search_radius_px
        step = self.search_step_px
        offsets = range(-radius, radius + 1, step)
        for dy in offsets:
            cy = track.y + dy
            if cy - self.radius < 0 or cy + self.radius >= height:
                continue
            for dx in offsets:
                cx = track.x + dx
                if cx - self.radius < 0 or cx + self.radius >= width:
                    continue
                patch = self._crop(pixels, cx, cy, width, height)
                if patch is None:
                    continue
                score = self._score(track.template, patch)
                if best is None or score > best[2]:
                    best = (cx, cy, score)
        return best

    def seed(self, frame: bytes, state: Any, *, captured_at: float | None = None) -> bool:
        """Anchor local templates from a fresh, model-generated VisualState."""
        stamp = time.monotonic() if captured_at is None else float(captured_at)
        now = time.monotonic()
        if not frame or stamp > now + 0.05 or (now - stamp) * 1000 > self.max_frame_age_ms:
            with self._lock:
                self._stats["stale_frames"] += 1
            return False
        image = self._decode(frame)
        if image is None:
            with self._lock:
                self._stats["disabled"] += 1
            return False
        width, height = image.size
        pixels = image.load()
        tracks: list[_Track] = []
        for entity in tuple(getattr(state, "entities", ()))[:self.max_entities]:
            x, y = getattr(entity, "x", None), getattr(entity, "y", None)
            confidence = getattr(entity, "confidence", 0.0)
            if (not isinstance(x, (int, float)) or not isinstance(y, (int, float))
                    or not 0 <= x <= 1 or not 0 <= y <= 1
                    or not isinstance(confidence, (int, float))
                    or confidence < self.min_entity_confidence):
                continue
            cx, cy = round(float(x) * (width - 1)), round(float(y) * (height - 1))
            template = self._crop(pixels, cx, cy, width, height)
            if template is None or max(template) - min(template) < 12:
                continue
            tracks.append(_Track(
                label=str(getattr(entity, "label", ""))[:80],
                category=str(getattr(entity, "category", ""))[:32],
                anchor_x=cx, anchor_y=cy, x=cx, y=cy,
                template=template, anchor_confidence=float(confidence),
                confidence=float(confidence),
            ))
        if not tracks:
            with self._lock:
                self._clear_locked()
                self._scene_summary = str(getattr(state, "scene_summary", ""))[:320]
                self._anchored_at = stamp
                self._last_frame_at = stamp
            return False
        with self._lock:
            self._tracks = tracks
            self._size = (width, height)
            self._scene_summary = str(getattr(state, "scene_summary", ""))[:320]
            self._anchored_at = stamp
            self._last_frame_at = stamp
            self._frames = 0
            self._last_state = None
            self._stats["seeds"] += 1
        return True

    def update(self, frame: bytes, *, captured_at: float | None = None) -> TrackedVisualState | None:
        """Track existing points in one newer frame; never discover new entities."""
        stamp = time.monotonic() if captured_at is None else float(captured_at)
        now = time.monotonic()
        if not frame or stamp > now + 0.05 or (now - stamp) * 1000 > self.max_frame_age_ms:
            with self._lock:
                self._stats["stale_frames"] += 1
            return None
        image = self._decode(frame)
        if image is None:
            with self._lock:
                self._stats["disabled"] += 1
            return None
        width, height = image.size
        pixels = image.load()
        with self._lock:
            if not self._tracks or stamp <= self._last_frame_at:
                return None
            if ((stamp - self._anchored_at) * 1000 > self.max_track_age_ms
                    or self._frames >= self.max_frames
                    or self._size != (width, height)):
                self._stats["lost_tracks"] += len(self._tracks)
                self._clear_locked()
                return None
            updated: list[_Track] = []
            for track in self._tracks:
                match = self._find(pixels, track, width, height)
                if match is None:
                    self._stats["lost_tracks"] += 1
                    continue
                x, y, score = match
                drift = math.hypot(x - track.anchor_x, y - track.anchor_y)
                if score < self.min_template_score or drift > self.max_drift_px:
                    self._stats["lost_tracks"] += 1
                    continue
                track.x, track.y = x, y
                track.confidence = min(track.anchor_confidence, score)
                updated.append(track)
            self._tracks = updated
            self._last_frame_at = stamp
            self._frames += 1
            self._stats["updates"] += 1
            if not updated:
                self._last_state = None
                return None
            age_ms = max(0.0, (stamp - self._anchored_at) * 1000)
            entities = tuple(TrackedEntity(
                label=track.label,
                category=track.category,
                x=track.x / max(1, width - 1),
                y=track.y / max(1, height - 1),
                confidence=track.confidence,
                age_ms=age_ms,
                frames_since_anchor=self._frames,
            ) for track in updated)
            self._last_state = TrackedVisualState(
                scene_summary=self._scene_summary,
                entities=entities,
                anchored_at=self._anchored_at,
                observed_at=stamp,
                frames_since_anchor=self._frames,
            )
            return self._last_state

    def latest_state(self, *, now: float | None = None) -> TrackedVisualState | None:
        current = time.monotonic() if now is None else now
        with self._lock:
            if self._last_state is None:
                return None
            if ((current - self._last_frame_at) * 1000 > self.max_frame_age_ms
                    or (current - self._anchored_at) * 1000 > self.max_track_age_ms):
                return None
            return self._last_state

    def _clear_locked(self) -> None:
        self._tracks = []
        self._last_state = None
        self._size = None
        self._frames = 0

    def reset(self) -> None:
        with self._lock:
            self._clear_locked()
            self._scene_summary = ""
            self._anchored_at = 0.0
            self._last_frame_at = 0.0

    def stats(self) -> dict[str, int]:
        with self._lock:
            return {
                **self._stats,
                "active_tracks": len(self._tracks),
                "frames_since_anchor": self._frames,
            }
