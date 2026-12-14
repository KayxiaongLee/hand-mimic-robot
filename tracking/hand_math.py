"""Turn MediaPipe's 21 hand points into one value per robot movement.

Each value runs from 0 (open hand) to 1 (closed hand). The robot hand has one
servo per finger plus a thumb swing, so these six values are everything it can
copy, and the virtual hand uses the same six so the two always agree.

MediaPipe point numbers (https://ai.google.dev/edge/mediapipe/solutions/vision/hand_landmarker):
    0 wrist
    1-4   thumb   (CMC, MCP, IP, tip)
    5-8   index   (MCP, PIP, DIP, tip)
    9-12  middle
    13-16 ring
    17-20 pinky
"""

from __future__ import annotations

import json
import math
from pathlib import Path

import numpy as np

VALUE_NAMES = ["thumb_curl", "thumb_swing", "index", "middle", "ring", "pinky"]

_FINGER_POINTS = {
    "index": [0, 5, 6, 7, 8],
    "middle": [0, 9, 10, 11, 12],
    "ring": [0, 13, 14, 15, 16],
    "pinky": [0, 17, 18, 19, 20],
    "thumb_curl": [1, 2, 3, 4],
}

# Raw readings for an average open hand and closed fist. Used until the person
# calibrates with their own hand. Finger and thumb_curl values are total bend
# in degrees; thumb_swing is thumb-tip-to-pinky-knuckle distance divided by
# palm length (so it does not change with distance from the camera).
# Defaults were measured on MediaPipe's sample photos (tests/images).
DEFAULT_CALIBRATION = {
    "open": {"thumb_curl": 35.0, "thumb_swing": 1.3, "index": 30.0, "middle": 30.0, "ring": 30.0, "pinky": 30.0},
    "closed": {"thumb_curl": 100.0, "thumb_swing": 0.55, "index": 235.0, "middle": 235.0, "ring": 235.0, "pinky": 235.0},
}


FINGERS = ("index", "middle", "ring", "pinky")

# A finger counts as fully closed (1.0) once it bends this fraction of the way
# from the calibrated open hand to the calibrated fist. Below that, the value
# rises in proportion. Needed because a finger folded inside a gesture (the ring
# and little finger in a peace sign) bends less at the knuckle than in a fist:
# in the live test it read only 0.58-0.77 against the fist. With 0.65 those read
# about 0.9-1.0. The thumb is not stretched: it already reached 0.7-1.0.
FINGER_FULLY_CLOSED_AT = 0.65
# Likewise a finger counts as fully open (0.0) below this fraction, so the small
# wobble of a straight finger (0.07-0.10 in the live test) is not stretched into
# a visible twitch.
FINGER_FULLY_OPEN_BELOW = 0.05


def _bend_degrees(u: np.ndarray, v: np.ndarray) -> float:
    """Angle between two bone directions: 0 when straight in line."""
    lengths = float(np.linalg.norm(u) * np.linalg.norm(v))
    if lengths < 1e-12:  # two points on top of each other: no direction to measure
        return 0.0
    cos = float(np.dot(u, v)) / lengths
    return math.degrees(math.acos(max(-1.0, min(1.0, cos))))


def raw_readings(points: np.ndarray) -> dict[str, float]:
    """Raw (uncalibrated) readings from a (21, 3) array of hand points.

    Use MediaPipe's world landmarks (metres, centred on the hand) so the
    readings do not depend on the camera's image shape.
    """
    out = {}
    for name, chain in _FINGER_POINTS.items():
        bones = [points[b] - points[a] for a, b in zip(chain, chain[1:])]
        out[name] = sum(_bend_degrees(u, v) for u, v in zip(bones, bones[1:]))
    palm_length = np.linalg.norm(points[9] - points[0]) + 1e-9
    out["thumb_swing"] = float(np.linalg.norm(points[4] - points[17]) / palm_length)
    return out


def normalise(raw: dict[str, float], calibration: dict) -> dict[str, float]:
    """Map raw readings onto 0 (open) .. 1 (closed) using a calibration."""
    out = {}
    for name in VALUE_NAMES:
        lo, hi = calibration["open"][name], calibration["closed"][name]
        span = hi - lo
        value = (raw[name] - lo) / span if abs(span) > 1e-6 else 0.0
        if name in FINGERS:
            value = (value - FINGER_FULLY_OPEN_BELOW) / (FINGER_FULLY_CLOSED_AT - FINGER_FULLY_OPEN_BELOW)
        out[name] = min(1.0, max(0.0, value))
    return out


def load_calibration(path: Path) -> dict:
    if path.exists():
        data = json.loads(path.read_text())
        # Fill in anything missing (for example a value added after the file was saved).
        for pose in ("open", "closed"):
            data.setdefault(pose, {})
            for name in VALUE_NAMES:
                data[pose].setdefault(name, DEFAULT_CALIBRATION[pose][name])
        return data
    return json.loads(json.dumps(DEFAULT_CALIBRATION))


def save_calibration(path: Path, calibration: dict) -> None:
    path.write_text(json.dumps(calibration, indent=2))


class OneEuroFilter:
    """Smooths a value: strong smoothing when it moves slowly (removes jitter),
    light smoothing when it moves fast (keeps lag low).
    Casiez et al., "1 Euro Filter", CHI 2012.
    """

    def __init__(self, min_cutoff: float = 1.5, beta: float = 1.0, d_cutoff: float = 1.0):
        self.min_cutoff, self.beta, self.d_cutoff = min_cutoff, beta, d_cutoff
        self._x = None
        self._dx = 0.0
        self._t = None

    @staticmethod
    def _alpha(cutoff: float, dt: float) -> float:
        tau = 1.0 / (2 * math.pi * cutoff)
        return 1.0 / (1.0 + tau / dt)

    def reset(self) -> None:
        self._x, self._t, self._dx = None, None, 0.0

    def __call__(self, x: float, t: float) -> float:
        if self._x is None or self._t is None or t <= self._t:
            self._x, self._t = x, t
            return x
        dt = t - self._t
        dx = (x - self._x) / dt
        a_d = self._alpha(self.d_cutoff, dt)
        self._dx = a_d * dx + (1 - a_d) * self._dx
        cutoff = self.min_cutoff + self.beta * abs(self._dx)
        a = self._alpha(cutoff, dt)
        self._x = a * x + (1 - a) * self._x
        self._t = t
        return self._x
