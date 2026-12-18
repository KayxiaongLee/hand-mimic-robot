# Hand Mimic Robot

A person's hand, seen by the laptop camera, is copied by a servo-driven robot hand and a virtual hand in Blender. See [PROJECT_PLAN.md](PROJECT_PLAN.md) for the hardware, how it fits together and the phases.

## Folders

| Folder | What is in it |
|---|---|
| `tracking/` | Phase 1: camera hand tracking. `hand_tracker.py` is the program; `hand_math.py` turns hand points into finger values. |
| `blender/` | Phase 2: `robot_hand_scene.py` builds the virtual robot hand in Blender and moves it live from the tracker. |
| `firmware/robot_hand_esp32/` | Phase 3: the program for the ESP32 board (ESP32-WROOM-32E). It makes the "RobotHand" Wi-Fi network and drives the PCA9685 servo board. Wi-Fi name and password go in `wifi_config.h`: copy `wifi_config.example.h` to make it. |
| `robot/` | Phase 3: `calibrate_servos.py` (find each servo's channel and safe limits), `servo_bridge.py` (makes the robot follow the tracker), `servo_config.json` (the saved limits). |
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

## Set up the robot (Phase 3)

The controller is an **ESP32-WROOM-32E development board** with a CH340 USB chip. (The first board, an ESP32-CAM, was dead, and its USB adapter used a counterfeit FTDI chip that Windows blocks.)

### 1. Load the program onto the ESP32 (already done on 8 December 2026)

1. Plug the ESP32 board into the laptop with its USB cable. It shows in Device Manager under "Ports (COM & LPT)" as "USB-SERIAL CH340 (COM14)". If it shows as "USB Serial" with a warning sign instead, the CH340 driver is missing: install it from https://www.wch-ic.com/downloads/CH341SER_EXE.html.
2. Upload (change `COM14` if Windows gave it another number):

```powershell
& "$env:LOCALAPPDATA\Programs\Arduino IDE\resources\app\lib\backend\resources\arduino-cli.exe" compile --upload --fqbn esp32:esp32:esp32 -p COM14 firmware\robot_hand_esp32
```

The program only needs uploading again if it is changed. It stays on the ESP32 when unplugged.

### 2. Wire it to the servo board

**Unplug the servo power first.** Connect 4 female-to-female jumper wires:

| ESP32 board | PCA9685 header |
|---|---|
| GND | GND |
| 3V3 | VCC (**not** 5V or VIN: 5 V on these pins damages the ESP32) |
| GPIO21 (labelled D21 or 21) | SDA |
| GPIO22 (labelled D22 or 22) | SCL |

Leave the PCA9685's V+ pin unconnected to the ESP32. The ESP32 gets its power from its USB cable (from the laptop, or any USB phone charger), and the servos get theirs from the green power board through the PCA9685's screw terminal. Only GND is shared.

Plug the servo power back in. The ESP32's blue LED shows its state (the red LED next to it is just the power light):

- **Slow blink:** ready, waiting for the laptop.
- **Fast blink:** it cannot find the servo board. Check the GND, 3V3, SDA and SCL wires.
- **Steady:** receiving positions.

### 3. Join the robot's Wi-Fi

On the laptop, join the Wi-Fi network **RobotHand**. The password is in `firmware/robot_hand_esp32/wifi_config.h`. The laptop has no internet while joined.

### 4. Calibrate the servos (once)

```powershell
.venv\Scripts\python robot\calibrate_servos.py
```

For each channel (`[` and `]` to change), press **Right** to power it and watch which part moves. Press **N** then 1-6 to say which finger it is (**N** then **0** if it is not part of the hand, such as the camera mount servos). Step it with the arrow keys to the finger's fully open position and press **O**, then to fully closed and press **C**. **Stop as soon as the finger reaches the end of its travel or the servo buzzes**, then back off a little before saving. Pushing further strips servo gears or bends linkages. Only the channel you are working on is powered. Everything is saved to `robot/servo_config.json` as you go.

### 5. Make the robot follow your hand (Phase 4)

With the robot on and the laptop on the RobotHand Wi-Fi, start these in separate PowerShell windows (Blender is optional):

```powershell
.venv\Scripts\python robot\servo_bridge.py
```

```powershell
.venv\Scripts\python tracking\hand_tracker.py
```

The bridge only moves calibrated servos, keeps them inside their saved limits and limits their speed. With the hand out of view the robot holds its pose. If the tracker stops, all servos go limp after 3 seconds. **Ctrl+C** in the bridge window switches all servos off. If the ESP32 hears nothing for 1 second (laptop closed, Wi-Fi lost), it switches all servos off by itself.

## Run the checks

```powershell
.venv\Scripts\python -m pytest tests
```

These test the angle maths and run the real hand model on four sample photos (fist, pointing up, peace sign, thumbs up) to confirm each finger reads as open or closed correctly. They also test the robot bridge and the calibration tool against a simulated ESP32 (`tests/fake_esp32.py`), which follows the same message rules as the real program.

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
