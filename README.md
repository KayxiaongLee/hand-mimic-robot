# Hand Mimic Robot

A person's hand, seen by the laptop camera, is copied by a servo-driven robot hand and a virtual hand in Blender. See [PROJECT_PLAN.md](PROJECT_PLAN.md) for the hardware, how it fits together and the phases.

## Folders

| Folder | What is in it |
|---|---|
| `tracking/` | Phase 1: camera hand tracking. `hand_tracker.py` is the program; `hand_math.py` turns hand points into finger values. |
| `blender/` | Phase 2: `robot_hand_scene.py` builds the virtual robot hand in Blender and moves it live from the tracker. |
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

A finger reads fully closed (1.0) once it bends 65% of the way to your fist, and fully open (0.0) below 5%. Without that, fingers folded inside a gesture (like the ring and little finger in a peace sign) only reached about 0.6, because they bend less at the knuckle than in a fist. Both numbers are set at the top of `tracking/hand_math.py` (`FINGER_FULLY_CLOSED_AT`, `FINGER_FULLY_OPEN_BELOW`). The thumb is not adjusted.

Each frame's values are also sent to `127.0.0.1:5005` (UDP, JSON) for the virtual hand:

```json
{"t": 1796637823.1, "hand": true, "values": {"thumb_curl": 0.1, "thumb_swing": 0.0, "index": 0.92, "middle": 0.95, "ring": 0.9, "pinky": 0.88}}
```

When no hand is in view, `"hand"` is `false` and `"values"` is `null`.

## Run the virtual hand (Blender)

Open Blender with the hand. Each time it is started this way it builds a fresh hand, so nothing needs saving:

```powershell
& "C:\Program Files\Blender Foundation\Blender 5.3\blender.exe" --python blender\robot_hand_scene.py
```

Then start the tracker (above) in a second PowerShell window. The order does not matter. The text under the hand shows the link's state:

- **Waiting for the tracker**: no messages arriving. Is the tracker running?
- **Tracking**: the hand is following.
- **No hand in view (holding last pose)**: the tracker is running but cannot see a hand.

The virtual hand is a right hand with its palm towards you, so it moves like your reflection when you hold up your right hand. Like the robot, each finger has one movement (open to closed), and the thumb can also swing across the palm.

On this laptop's Intel graphics the hand updates about 28 times a second, keeping up with the tracker.

## Run the checks

```powershell
.venv\Scripts\python -m pytest tests
```

These test the angle maths and run the real hand model on four sample photos (fist, pointing up, peace sign, thumbs up) to confirm each finger reads as open or closed correctly.

Checks for the Blender hand (finger and thumb bend directions, and the live link), run inside Blender with no window:

```powershell
& "C:\Program Files\Blender Foundation\Blender 5.3\blender.exe" -b --factory-startup --python tests\blender_check.py
```

Add `-- <folder>` at the end to also save a picture of each test pose into that folder.

## Licence and credits

MIT licence, see [LICENSE](LICENSE).

The robot hand was bought, not designed by me: 3D-printed fingers and joints, a metal plate forming the palm and back, and Hiwonder LFD-01 servos.

Built with help from Claude (Anthropic's AI assistant) for debugging and code structure. All hardware setup and wiring, testing, real-world debugging and final decisions were done by me.

The sample hand photos in `tests/images/` are from Google's MediaPipe project (Apache License 2.0); see [tests/images/CREDITS.md](tests/images/CREDITS.md).
