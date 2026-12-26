from __future__ import annotations

import time

from PIL import Image

from overmind_browser.cognition import VisualEntity, VisualState
from overmind_browser.tracking import VisualEntityTracker


def _frame(center_x: int, center_y: int = 40) -> bytes:
    image = Image.new("L", (120, 90), 18)
    for dy in range(-4, 5):
        for dx in range(-4, 5):
            # Deterministic textured patch, distinct from the flat background.
            value = 55 + ((dx * 37 + dy * 53 + dx * dy * 11) % 190)
            image.putpixel((center_x + dx, center_y + dy), value)
    from io import BytesIO
    buffer = BytesIO()
    image.save(buffer, format="PNG")
    return buffer.getvalue()


def _state(x: float = 50 / 119, confidence: float = 0.99) -> VisualState:
    return VisualState(
        scene_summary="synthetic test scene",
        entities=(VisualEntity("player", "player", x, 40 / 89, confidence),),
    )


def test_tracker_follows_small_local_motion_and_marks_output_unverified():
    tracker = VisualEntityTracker(search_radius_px=12, search_step_px=1)
    first = _frame(50)
    assert tracker.seed(first, _state(), captured_at=time.monotonic())
    time.sleep(0.005)
    tracked = tracker.update(_frame(54), captured_at=time.monotonic())
    assert tracked is not None
    assert tracked.entities[0].x == 54 / 119
    assert tracked.entities[0].confidence >= 0.90
    assert tracked.is_verified is False
    assert tracked.source == "local_template_tracking"


def test_tracker_rejects_stale_seed_and_low_confidence_entities():
    tracker = VisualEntityTracker()
    assert not tracker.seed(_frame(50), _state(), captured_at=time.monotonic() - 2)
    assert not tracker.seed(_frame(50), _state(confidence=0.2),
                            captured_at=time.monotonic())
    assert tracker.stats()["active_tracks"] == 0
    assert tracker.stats()["stale_frames"] == 1


def test_tracker_drops_tracks_that_exceed_anchor_drift_limit():
    tracker = VisualEntityTracker(
        search_radius_px=32, search_step_px=1, max_drift_px=10,
    )
    assert tracker.seed(_frame(40), _state(x=40 / 119), captured_at=time.monotonic())
    time.sleep(0.005)
    assert tracker.update(_frame(60), captured_at=time.monotonic()) is None
    assert tracker.stats()["active_tracks"] == 0
    assert tracker.stats()["lost_tracks"] == 1


def test_tracker_requires_reanchor_after_bounded_frame_count():
    tracker = VisualEntityTracker(max_frames=1, search_radius_px=8, search_step_px=1)
    assert tracker.seed(_frame(50), _state(), captured_at=time.monotonic())
    time.sleep(0.005)
    assert tracker.update(_frame(51), captured_at=time.monotonic()) is not None
    time.sleep(0.005)
    assert tracker.update(_frame(52), captured_at=time.monotonic()) is None
    assert tracker.stats()["active_tracks"] == 0
    assert tracker.seed(_frame(52), _state(x=52 / 119), captured_at=time.monotonic())
    assert tracker.stats()["frames_since_anchor"] == 0


def test_tracker_latest_state_expires_and_reset_clears_all_tracks():
    tracker = VisualEntityTracker()
    assert tracker.seed(_frame(50), _state(), captured_at=time.monotonic())
    time.sleep(0.005)
    tracked = tracker.update(_frame(50), captured_at=time.monotonic())
    assert tracked is not None
    assert tracker.latest_state(now=time.monotonic() + 1) is None
    tracker.reset()
    assert tracker.latest_state() is None
    assert tracker.stats()["active_tracks"] == 0
