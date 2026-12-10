# Hand Mimic Robot

A person's hand, seen by the laptop camera, is copied by a servo-driven robot hand and a virtual hand in Blender. See [PROJECT_PLAN.md](PROJECT_PLAN.md) for the hardware, how it fits together and the phases.

## Folders

| Folder | What is in it |
|---|---|
| `tracking/` | Phase 1: camera hand tracking. `hand_tracker.py` is the program; `hand_math.py` turns hand points into finger values. |
| `models/` | MediaPipe's hand model (`hand_landmarker.task`). |
| `tests/` | Automatic checks, plus MediaPipe's sample hand photos in `tests/images/`. |

## First-time setup (Windows, PowerShell, in this folder)

Needs [uv](https://docs.astral.sh/uv/).

```powershell
uv venv --python 3.11 .venv
```

```powershell
uv pip install --python .venv\Scripts\python.exe -r requirements.txt
```

If `models\hand_landmarker.task` is missing, download it:

```powershell
curl.exe -L -o models\hand_landmarker.task https://storage.googleapis.com/mediapipe-models/hand_landmarker/hand_landmarker/float16/latest/hand_landmarker.task
```

## Run the hand tracker

```powershell
.venv\Scripts\python tracking\hand_tracker.py
```

A window opens showing the camera (mirrored, like a mirror) with the hand points drawn on it. The six bars on the left show each robot movement from 0 (open) to 1 (closed): thumb bend, thumb swing, index, middle, ring, pinky.

**Calibrate it to your hand once.** Click the window so it gets the key presses, then:

1. Hold your hand fully open, fingers together, facing the camera. Press **O**.
2. Make a fist with the thumb tucked across the fingers. Press **C**.

This is saved in `tracking/calibration.json` and used every time from then on. **R** goes back to the defaults. **Q** or **Esc** quits.

Each frame's values are also sent to `127.0.0.1:5005` (UDP, JSON) for the virtual hand:

```json
{"t": 1796637823.1, "hand": true, "values": {"thumb_curl": 0.1, "thumb_swing": 0.0, "index": 0.92, "middle": 0.95, "ring": 0.9, "pinky": 0.88}}
```

When no hand is in view, `"hand"` is `false` and `"values"` is `null`.

## Run the checks

```powershell
.venv\Scripts\python -m pytest tests
```

These test the angle maths and run the real hand model on four sample photos (fist, pointing up, peace sign, thumbs up) to confirm each finger reads as open or closed correctly.

## Licence and credits

MIT licence, see [LICENSE](LICENSE).

The robot hand was bought, not designed by me: 3D-printed fingers and joints, a metal plate forming the palm and back, and Hiwonder LFD-01 servos.

Built with help from Claude (Anthropic's AI assistant) for debugging and code structure. All hardware setup and wiring, testing, real-world debugging and final decisions were done by me.

The sample hand photos in `tests/images/` are from Google's MediaPipe project (Apache License 2.0); see [tests/images/CREDITS.md](tests/images/CREDITS.md).
