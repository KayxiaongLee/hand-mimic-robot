"""Checks for the finger-value maths.

Run from the project folder:  .venv\\Scripts\\python -m pytest tests
"""

import sys
from pathlib import Path

import numpy as np
import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tracking"))

from hand_math import (  # noqa: E402
    DEFAULT_CALIBRATION,
    FINGER_FULLY_CLOSED_AT,
    FINGER_FULLY_OPEN_BELOW,
    VALUE_NAMES,
    OneEuroFilter,
    load_calibration,
    normalise,
    raw_readings,
)


def _flat_hand() -> np.ndarray:
    """A made-up flat hand: every finger a straight line out of the palm."""
    p = np.zeros((21, 3))
    for base, x in ((5, -0.02), (9, 0.0), (13, 0.02), (17, 0.04)):
        for i in range(4):
            p[base + i] = [x, 0.08 + 0.03 * i, 0.0]
    for i in range(4):  # thumb sticking out sideways
        p[1 + i] = [-0.03 - 0.025 * i, 0.03 + 0.01 * i, 0.0]
    return p


def test_straight_fingers_have_no_bend():
    raw = raw_readings(_flat_hand())
    for name in ("middle", "thumb_curl"):
        assert raw[name] == pytest.approx(0.0, abs=1e-3)  # degrees; acos amplifies rounding near 0


def test_right_angle_at_one_joint_reads_90_degrees():
    p = _flat_hand()
    # Bend the middle finger 90 degrees at its middle joint (PIP = point 10).
    p[11] = p[10] + [0, 0, 0.03]
    p[12] = p[10] + [0, 0, 0.06]
    assert raw_readings(p)["middle"] == pytest.approx(90.0, abs=1e-6)


def test_normalise_clamps_to_0_and_1():
    way_open = {n: DEFAULT_CALIBRATION["open"][n] - 1000 * np.sign(
        DEFAULT_CALIBRATION["closed"][n] - DEFAULT_CALIBRATION["open"][n]) for n in VALUE_NAMES}
    assert all(v == 0.0 for v in normalise(way_open, DEFAULT_CALIBRATION).values())
    assert all(v == 1.0 for v in normalise(DEFAULT_CALIBRATION["closed"], DEFAULT_CALIBRATION).values())


def test_finger_counts_as_closed_before_a_full_fist():
    cal = DEFAULT_CALIBRATION
    def raw_at(fraction):
        return {n: cal["open"][n] + fraction * (cal["closed"][n] - cal["open"][n]) for n in VALUE_NAMES}
    at_threshold = normalise(raw_at(FINGER_FULLY_CLOSED_AT), cal)
    assert all(at_threshold[n] == pytest.approx(1.0) for n in ("index", "middle", "ring", "pinky"))
    mid = (FINGER_FULLY_OPEN_BELOW + FINGER_FULLY_CLOSED_AT) / 2
    halfway = normalise(raw_at(mid), cal)
    assert halfway["index"] == pytest.approx(0.5)  # in proportion between the two margins
    assert halfway["thumb_curl"] == pytest.approx(mid)  # thumb not stretched
    assert normalise(raw_at(FINGER_FULLY_OPEN_BELOW), cal)["index"] == 0.0


def test_missing_calibration_file_gives_defaults(tmp_path):
    assert load_calibration(tmp_path / "nope.json") == DEFAULT_CALIBRATION


def test_filter_removes_jitter_but_follows_a_real_move():
    f = OneEuroFilter()
    rng = np.random.default_rng(0)
    t = 0.0
    held = []
    for _ in range(60):  # hand held still at 0.5 with camera noise
        t += 1 / 30
        held.append(f(0.5 + rng.normal(0, 0.03), t))
    assert np.std(held[20:]) < 0.015
    for _ in range(10):  # then the finger snaps closed
        t += 1 / 30
        out = f(1.0, t)
    assert out > 0.9


# --- Real model on real photos -------------------------------------------------

MODEL = ROOT / "models" / "hand_landmarker.task"
IMAGES = ROOT / "tests" / "images"


@pytest.fixture(scope="module")
def landmarker():
    if not MODEL.exists():
        pytest.skip("hand model not downloaded")
    import mediapipe as mp
    from mediapipe.tasks.python import BaseOptions, vision

    lm = vision.HandLandmarker.create_from_options(
        vision.HandLandmarkerOptions(base_options=BaseOptions(model_asset_path=str(MODEL))))

    def values(name):
        r = lm.detect(mp.Image.create_from_file(str(IMAGES / f"{name}.jpg")))
        assert r.hand_world_landmarks, f"no hand found in {name}.jpg"
        p = np.array([[q.x, q.y, q.z] for q in r.hand_world_landmarks[0]])
        return normalise(raw_readings(p), DEFAULT_CALIBRATION)

    yield values
    lm.close()


def test_fist(landmarker):
    v = landmarker("fist")
    assert all(v[n] > 0.8 for n in ("index", "middle", "ring", "pinky", "thumb_curl"))


def test_pointing_up(landmarker):
    v = landmarker("pointing_up")
    assert v["index"] < 0.2
    assert all(v[n] > 0.8 for n in ("middle", "ring", "pinky"))


def test_victory(landmarker):
    v = landmarker("victory")
    assert v["index"] < 0.2 and v["middle"] < 0.2
    # Folded inside the gesture, these bend less than in a fist, but should still read as closed.
    assert v["ring"] > 0.85 and v["pinky"] > 0.85


def test_thumb_up(landmarker):
    v = landmarker("thumb_up")
    assert v["thumb_curl"] < 0.3 and v["thumb_swing"] < 0.2
    assert all(v[n] > 0.8 for n in ("index", "middle", "ring", "pinky"))
