"""Live hand tracking from the laptop camera (Phase 1).

Shows the camera with the 21 hand points drawn on it, and six bars, one per
robot movement, from 0 (open) to 1 (closed). Each frame's values are also sent
as a small JSON message over UDP so the virtual hand (Phase 2) and the robot
(Phase 3) can follow along.

Run from the project folder:
    .venv\\Scripts\\python tracking\\hand_tracker.py

Keys (click the window first):
    O  hold your hand fully open, then press O to save it as "open"
    C  make a fist with the thumb tucked across, then press C to save it as "closed"
    R  forget your calibration and go back to the defaults
    Q  or Esc to quit
"""

from __future__ import annotations

import argparse
import json
import socket
import time
from collections import deque
from pathlib import Path

import cv2
import mediapipe as mp
import numpy as np
from mediapipe.tasks.python import BaseOptions, vision

from hand_math import (
    DEFAULT_CALIBRATION,
    VALUE_NAMES,
    OneEuroFilter,
    load_calibration,
    normalise,
    raw_readings,
    save_calibration,
)

ROOT = Path(__file__).resolve().parents[1]
MODEL_PATH = ROOT / "models" / "hand_landmarker.task"
CALIBRATION_PATH = ROOT / "tracking" / "calibration.json"

# Where each frame's finger values are sent: 5005 is the virtual hand (Phase 2),
# 5007 is the robot bridge (robot/servo_bridge.py). Nothing listening is fine.
SEND_TO = [("127.0.0.1", 5005), ("127.0.0.1", 5007)]

# Calibration averages this many recent frames so one noisy frame cannot spoil it.
CALIBRATION_FRAMES = 15

HAND_CONNECTIONS = [
    (0, 1), (1, 2), (2, 3), (3, 4),
    (0, 5), (5, 6), (6, 7), (7, 8),
    (5, 9), (9, 10), (10, 11), (11, 12),
    (9, 13), (13, 14), (14, 15), (15, 16),
    (13, 17), (17, 18), (18, 19), (19, 20), (0, 17),
]

LABELS = {
    "thumb_curl": "Thumb bend",
    "thumb_swing": "Thumb swing",
    "index": "Index",
    "middle": "Middle",
    "ring": "Ring",
    "pinky": "Pinky",
}


def open_camera(index: int) -> cv2.VideoCapture:
    # Use the default driver (Media Foundation on Windows). On this laptop it gives
    # 30 fps; DirectShow (cv2.CAP_DSHOW) only gave 10.
    cap = cv2.VideoCapture(index)
    cap.set(cv2.CAP_PROP_FRAME_WIDTH, 640)
    cap.set(cv2.CAP_PROP_FRAME_HEIGHT, 480)
    if not cap.isOpened():
        raise SystemExit(f"Could not open camera {index}. Is another app using it?")
    return cap


def draw_hand(frame: np.ndarray, landmarks) -> None:
    h, w = frame.shape[:2]
    pts = [(int(p.x * w), int(p.y * h)) for p in landmarks]
    for a, b in HAND_CONNECTIONS:
        cv2.line(frame, pts[a], pts[b], (255, 255, 255), 2, cv2.LINE_AA)
    for x, y in pts:
        cv2.circle(frame, (x, y), 4, (0, 140, 255), -1, cv2.LINE_AA)


def draw_panel(frame: np.ndarray, values: dict | None, status: str, fps: float) -> None:
    x0, y0, bar_w = 10, 30, 150
    cv2.rectangle(frame, (0, 0), (290, 30 + 28 * len(VALUE_NAMES) + 10), (30, 30, 30), -1)
    cv2.putText(frame, f"{fps:4.1f} fps", (x0, 20), cv2.FONT_HERSHEY_SIMPLEX, 0.5, (200, 200, 200), 1, cv2.LINE_AA)
    for i, name in enumerate(VALUE_NAMES):
        y = y0 + 28 * i
        cv2.putText(frame, LABELS[name], (x0, y + 15), cv2.FONT_HERSHEY_SIMPLEX, 0.5, (230, 230, 230), 1, cv2.LINE_AA)
        bx = x0 + 110
        cv2.rectangle(frame, (bx, y + 3), (bx + bar_w, y + 19), (80, 80, 80), 1)
        if values is not None:
            v = values[name]
            cv2.rectangle(frame, (bx, y + 3), (bx + int(bar_w * v), y + 19), (0, 200, 120), -1)
            cv2.putText(frame, f"{v:.2f}", (bx + bar_w + 5, y + 16), cv2.FONT_HERSHEY_SIMPLEX, 0.45,
                        (230, 230, 230), 1, cv2.LINE_AA)
    h = frame.shape[0]
    cv2.rectangle(frame, (0, h - 50), (frame.shape[1], h), (30, 30, 30), -1)
    cv2.putText(frame, status, (10, h - 30), cv2.FONT_HERSHEY_SIMPLEX, 0.5, (0, 220, 255), 1, cv2.LINE_AA)
    cv2.putText(frame, "O = save open hand   C = save fist   R = reset   Q = quit", (10, h - 10),
                cv2.FONT_HERSHEY_SIMPLEX, 0.45, (200, 200, 200), 1, cv2.LINE_AA)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--camera", type=int, default=0, help="camera number (default 0, the built-in camera)")
    parser.add_argument("--frames", type=int, default=0,
                        help="check mode: run this many frames with no window, print a summary and stop")
    args = parser.parse_args()
    headless = args.frames > 0

    if not MODEL_PATH.exists():
        raise SystemExit(f"Hand model missing: {MODEL_PATH}. See README.md for the download link.")

    landmarker = vision.HandLandmarker.create_from_options(vision.HandLandmarkerOptions(
        base_options=BaseOptions(model_asset_path=str(MODEL_PATH)),
        running_mode=vision.RunningMode.VIDEO,
        num_hands=1,
    ))
    cap = open_camera(args.camera)
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)

    calibration = load_calibration(CALIBRATION_PATH)
    filters = {n: OneEuroFilter() for n in VALUE_NAMES}
    recent_raw: deque = deque(maxlen=CALIBRATION_FRAMES)
    status = "Calibrated from file" if CALIBRATION_PATH.exists() else "Using default calibration: press O then C"
    start = time.monotonic()
    last_ts = -1
    frame_times: deque = deque(maxlen=30)
    frames_read = frames_with_hand = 0

    try:
        while True:
            ok, frame = cap.read()
            if not ok:
                if headless:
                    break
                status = "Camera gave no picture"
                continue
            frames_read += 1
            now = time.monotonic()
            frame_times.append(now)
            fps = (len(frame_times) - 1) / (frame_times[-1] - frame_times[0]) if len(frame_times) > 1 else 0.0

            frame = cv2.flip(frame, 1)  # mirror, so it moves like looking in a mirror
            rgb = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
            ts = max(int((now - start) * 1000), last_ts + 1)  # must always increase
            last_ts = ts
            result = landmarker.detect_for_video(mp.Image(image_format=mp.ImageFormat.SRGB, data=rgb), ts)

            values = None
            if result.hand_world_landmarks:
                frames_with_hand += 1
                points = np.array([[p.x, p.y, p.z] for p in result.hand_world_landmarks[0]])
                raw = raw_readings(points)
                recent_raw.append(raw)
                target = normalise(raw, calibration)
                values = {n: filters[n](target[n], now) for n in VALUE_NAMES}
                draw_hand(frame, result.hand_landmarks[0])
            else:
                recent_raw.clear()
                for f in filters.values():
                    f.reset()

            message = json.dumps({"t": round(time.time(), 3), "hand": values is not None,
                                  "values": {k: round(v, 3) for k, v in values.items()} if values else None})
            for addr in SEND_TO:
                try:
                    sock.sendto(message.encode(), addr)
                except OSError:
                    pass  # nothing listening yet is fine

            if headless:
                if frames_read >= args.frames:
                    break
                continue

            draw_panel(frame, values, status, fps)
            cv2.imshow("Robot Hand - tracking", frame)
            key = cv2.waitKey(1) & 0xFF
            if key in (ord("q"), 27):
                break
            if key in (ord("o"), ord("c")):
                pose = "open" if key == ord("o") else "closed"
                if len(recent_raw) < CALIBRATION_FRAMES:
                    status = "Hold your hand in view for a moment, then try again"
                else:
                    for n in VALUE_NAMES:
                        calibration[pose][n] = float(np.mean([r[n] for r in recent_raw]))
                    save_calibration(CALIBRATION_PATH, calibration)
                    status = f"Saved {'OPEN hand' if pose == 'open' else 'FIST'}" + (
                        "" if pose == "closed" else ": now make a fist and press C")
            if key == ord("r"):
                calibration = json.loads(json.dumps(DEFAULT_CALIBRATION))
                CALIBRATION_PATH.unlink(missing_ok=True)
                status = "Back to default calibration"
            if cv2.getWindowProperty("Robot Hand - tracking", cv2.WND_PROP_VISIBLE) < 1:
                break  # window closed with the X button
    finally:
        cap.release()
        landmarker.close()
        cv2.destroyAllWindows()

    if headless:
        elapsed = time.monotonic() - start
        print(f"frames read: {frames_read}, with a hand: {frames_with_hand}, "
              f"{elapsed:.1f} s in all (includes camera start-up), last 30 frames at {fps:.1f} fps")


if __name__ == "__main__":
    main()
