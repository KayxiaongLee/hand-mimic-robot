# Robot Hand: Project Plan

This file records what the hardware is, how the finished system will work, and the steps to get there.

## Goal

A person moves their own hand in front of a laptop's built-in camera. Software on the laptop detects the hand and finger positions, and two hands copy the movement in real time:

1. **The physical robot hand** (servo-driven, bought ready-made).
2. **A virtual hand** on screen (built in Blender).

## What I have (from the photos, 7 December 2026)

| Item | What it is | Notes |
|---|---|---|
| Robot hand | Five-finger hand. Each finger is moved by a linkage (the silver metal bars) driven by one small servo on the back of the palm. The thumb has a separate servo (white horn, bottom centre) that swings it in and out through a push-rod. | Expect **5 or 6 servos** (4 fingers, thumb bend, thumb swing). Confirm by counting the plugs on the servo board. One servo per finger means each finger has **one** movement: open to closed. The joints of a finger cannot bend separately. |
| Servo driver board | Blue **PCA9685** 16-channel servo driver. Servos plug into the 3-pin rows (brown = ground, red = power, orange = signal). The green screw terminal (V+) is the servo power input. | This board cannot work alone. It needs a controller talking to it over **I2C** (the SDA/SCL pins on its 6-pin header). The green, blue and purple jumper wires on that header are currently loose: nothing is controlling the board yet. |
| Power board | Green adjustable DC-DC converter with a 4-digit display, CC/CV/OUT lights, four buttons (SET, up, down, OK), two USB-A outputs, a barrel-jack input and screw-terminal input/output. Its output terminal feeds the PCA9685's V+ terminal. | Turns the battery (or tomorrow's charger) into a steady voltage for the servos. In the battery photo the display appears to read about **5.1 V**, which is right for these servos (they want 4.8–6 V). |
| Battery (temporary) | Blue pack of Li-ion cells (looks like 2–3 × 18650), taped, with a barrel plug into the power board. | Being replaced by a wall charger arriving 8 December 2026. See safety notes below. |
| Pan/tilt camera mount | Round rotating base with a servo, a blue SG90 micro servo for tilt, and a small camera module on a ribbon cable. | **Not needed for the goal**, because I am using the laptop camera. Its servos may also be plugged into the PCA9685, so they will show up during calibration. |
| NVIDIA Jetson (top left of the photos) | Not part of this project. | Ignore. |
| ESP32-CAM + ESP32-CAM-MB | The **ESP32-CAM** (top board) is the microcontroller that will drive the servo board. The **ESP32-CAM-MB** (bottom board, micro-USB and RST button) is only a USB adapter for uploading programs to it. | The camera lens module is not needed; it can be unplugged or left on. See "What controls the servo board" below. |
| Laptop | Built-in camera ("Integrated Camera") detected. Blender 5.3 installed. Python 3.11 available through uv. | Runs the camera tracking and the virtual hand. |

## How it will work

```
 Laptop camera
      |
      v
 1. Hand tracker (Python, MediaPipe)  -- finds 21 points on the hand, 30 times a second
      |
      v
 2. Finger values  -- one number per finger, 0 = open, 1 = closed, plus thumb swing
      |                (calibrated to the person's own open hand and fist, smoothed to remove jitter)
      |
      +-------------------------+
      v                         v
 3a. Virtual hand          3b. Hardware bridge
     (Blender script            (sends the values to a controller,
      bends the fingers)         which turns them into servo positions)
                                  |
                                  v
                            PCA9685 -> servos -> robot hand
```

The tracker sends the same small message (the finger values) to both hands, so the virtual hand and the physical hand always agree. Because the physical hand has one movement per finger, the virtual hand will be built the same way. It becomes a "digital twin" of the robot rather than a perfect human hand. A more detailed virtual hand can come later if wanted.

### The missing piece: what controls the servo board

The laptop has no I2C pins, so something must sit between the laptop and the PCA9685. I have an **ESP32-CAM** for this.

**The catch:** when the ESP32-CAM is plugged into its USB board (the MB), all of its pins are inside the MB's sockets, so nothing else can be connected to them. So the two boards are used like this:

1. **To upload a program:** ESP32-CAM sits on the MB, MB plugged into the laptop by USB.
2. **To run the hand:** take the ESP32-CAM off the MB and connect it straight to the PCA9685 with female-to-female jumper wires. The laptop sends the finger values over **Wi-Fi**. The ESP32 can make its own small Wi-Fi network for the laptop to join, which works anywhere, including on college networks that block devices from talking to each other. The laptop has no internet while it is joined to that network.

**Wiring (ESP32-CAM ↔ PCA9685 6-pin header):**

| ESP32-CAM pin | PCA9685 pin | Why |
|---|---|---|
| GND | GND | Shared ground |
| 3V3 | VCC | Powers the PCA9685's logic at 3.3 V. **Must be 3.3 V, not 5 V:** the PCA9685 board pulls its SDA/SCL lines up to VCC, and the ESP32 is damaged by 5 V on its pins. |
| IO15 | SDA | I2C data |
| IO14 | SCL | I2C clock |
| 5V | V+ | Powers the ESP32-CAM from the servo supply (about 5.1 V) |

Pins to avoid on the ESP32-CAM: IO4 (switches on the bright white flash LED), IO16 (used inside the board for memory), IO0, IO2 and IO12 (they affect how the board starts up). Leave the micro-SD slot empty.

**Risk:** powering the ESP32 from the servo supply means that when several servos move at once, the voltage can dip and the ESP32 may restart. If that happens, power the ESP32-CAM from a separate 5 V source (for example, one of the green board's USB outputs through a USB breakout) and keep only GND shared.

**Simpler alternative if it gives trouble:** an ordinary ESP32 DevKit or Arduino Nano costs very little, has its own USB port and has all pins free, so it could stay plugged into the laptop by USB with no Wi-Fi.

## Phases

Each phase lists how I will know it works before moving on.

### Phase 0: Safe bench setup (today, on the battery)
- Measure the battery voltage (most power boards show the input when you press SET or OK; otherwise use a multimeter).
- Confirm the power board's output is set to about 5.0–6.0 V before any servo moves.
- Check every servo plug is the right way round on the PCA9685 (brown wire on the GND row).
- Write down which PCA9685 channel each servo is plugged into.
- **Done when:** output voltage confirmed, plug orientation checked, channel list written.

### Phase 1: Hand tracking on the laptop (built 7 December 2026; needs a live test with a hand, see README.md)
- Python environment (Python 3.11 + OpenCV + MediaPipe Hand Landmarker).
- Show the camera image with the 21 hand points drawn on it.
- Turn the points into finger values: one bend value per finger, plus thumb swing.
- Calibration step: hold an open hand, then a fist, so 0 and 1 match this person.
- Smoothing so values do not jitter.
- **Done when:** each value moves from about 0 to about 1 as that finger closes, the other fingers' values stay still, and the readout is steady when the hand is still.

### Phase 2: Virtual hand in Blender (built 7 December 2026; tested with sent test messages, not yet with a real hand on camera)
- Build a hand in Blender with an armature (bones): palm plus five fingers, laid out like the robot.
- A script inside Blender listens for the finger values and bends the bones live.
- **Done when:** opening, closing and moving single fingers in front of the camera is mirrored in Blender with no visible lag.

### Phase 3: Controller + servo calibration (software built 7 December 2026 and tested against a simulated ESP32; needs the real board uploaded, wired and calibrated, see README.md)
- Upload the servo program to the ESP32-CAM using the MB, then wire it to the PCA9685 as in the table above.
- Laptop joins the ESP32's Wi-Fi network and sends test positions.
- Calibration tool: move one servo at a time in small steps to find its safe open and closed positions. **Never drive a finger past where the linkage stops.** That strips servo gears or bends the linkages.
- Save the limits and the direction of each servo in a settings file.
- **Done when:** every finger moves through its full range on command without buzzing or straining at the ends.

### Phase 4: Physical hand follows the real hand (bridge built with Phase 3: robot/servo_bridge.py)
- Connect the finger values to the hardware bridge.
- Software limits from Phase 3 are always applied, whatever the tracker sends.
- If the hand leaves the camera view, the robot holds its last position (or opens slowly), and does not jump.
- **Done when:** the robot hand copies open hand, fist, pointing, peace sign and thumbs-up, and both hands move together.

### Phase 5: Tidy up
- One command starts everything.
- A stop key that relaxes all servos.
- Short instructions for running it.

## Power and safety notes

- **Servo current.** Small servos like these can each draw roughly 0.5–0.8 A when moving hard or straining. Six to eight together can briefly need 3–5 A. If the supply cannot keep up, the servos twitch and the controller may reset. If that happens, check the power board's current limit (CC setting).
- **The temporary battery.** Li-ion cells taped together with no visible protection board should be watched: do not leave it connected and unattended, do not run it completely flat (stop when each cell is around 3.2 V, so about 6.4 V for 2 cells or 9.6 V for 3), and unplug it when not in use. If it gets warm, swells or smells, disconnect it.
- **Tomorrow's wall charger.** Before plugging it in, check two things on its label: (1) its voltage is within the power board's input range, which should be printed on the board or its listing; and (2) it can supply enough power. For 5 V at 5 A for the servos (25 W), a 12 V adapter needs to supply at least about 2.5–3 A. Also check the barrel plug is centre-positive like the battery's.
- **Shared ground.** The controller's GND must be connected to the PCA9685 GND. Never power the servos from the ESP32's pins.

## Open questions

1. **Are there female-to-female jumper wires?** At least 5 are needed to connect the ESP32-CAM to the PCA9685. *(Needed before Phase 3.)*
2. Did the kit come with documentation or sample code? A channel list or example program would save calibration time.
3. What exactly is the charger arriving tomorrow (volts and amps on the label)?
4. Where were the loose green/blue/purple wires on the PCA9685 header meant to connect?
5. Is the robot a left or a right hand? This only affects the direction of the thumb swing, which can be flipped in settings.
