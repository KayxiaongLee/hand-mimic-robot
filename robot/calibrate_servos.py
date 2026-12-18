"""Find which channel moves which finger, and each servo's safe open and closed positions.

Run from the project folder, with the laptop joined to the "RobotHand" Wi-Fi and
the servo power on:
    .venv\\Scripts\\python robot\\calibrate_servos.py

Only the channel you are working on is powered; all others stay limp.

Keys:
    [ ]          previous / next channel (0-15)
    Left Right   move 10 microseconds   (small step)
    Down Up      move 50 microseconds   (bigger step)
    Space        switch this servo off (limp)
    N then 1-6   say which finger this channel moves:
                 1 thumb bend  2 thumb swing  3 index  4 middle  5 ring  6 pinky
                 (N then 0: this channel is not part of the hand, e.g. the camera mount)
    O            save the current position as this finger's OPEN position
    C            save the current position as this finger's CLOSED position
    Q            quit (all servos off; everything is already saved)

Move in small steps. Stop as soon as the finger reaches the end of its travel or
the servo starts to buzz or strain: going further strips gears or bends linkages.
Then back off 20-30 microseconds and save there.
"""

from __future__ import annotations

import sys
import time

from servo_link import (
    CHANNELS,
    LABELS,
    SAFE_MAX_US,
    SAFE_MIN_US,
    VALUE_NAMES,
    RobotLink,
    load_config,
    save_config,
)

START_US = 1500   # servo middle position: where an unknown channel starts
SMALL_STEP, BIG_STEP = 10, 50


class Calibrator:
    def __init__(self, config: dict, save):
        self.config = config
        self.save = save
        self.channel = 0
        self.pulse = START_US
        self.powered = False
        self.waiting_for_finger = False
        self.message = "Press Right to power channel 0 at the middle position"

    # --- Helpers ---
    def finger_on_channel(self, channel: int | None = None) -> str | None:
        channel = self.channel if channel is None else channel
        for name, servo in self.config["servos"].items():
            if servo.get("channel") == channel:
                return name
        return None

    def _start_position(self) -> int:
        finger = self.finger_on_channel()
        if finger and self.config["servos"][finger].get("open_us"):
            return self.config["servos"][finger]["open_us"]
        return START_US

    def _select(self, channel: int) -> None:
        self.channel = channel % CHANNELS
        self.powered = False
        self.pulse = self._start_position()
        finger = self.finger_on_channel()
        self.message = (f"Channel {self.channel} ({LABELS[finger] if finger else 'not assigned'}). "
                        f"Press Right to power it at {self.pulse} us")

    def _move(self, delta: int) -> None:
        if not self.powered:
            self.powered = True  # first press: power at the start position, do not move yet
            self.message = f"Powered at {self.pulse} us. Watch which part moves as you step."
            return
        new = self.pulse + delta
        if not SAFE_MIN_US <= new <= SAFE_MAX_US:
            self.message = f"Stopped at the safety limit ({SAFE_MIN_US}-{SAFE_MAX_US} us)"
            return
        self.pulse = new
        self.message = ""

    def _assign(self, key: str) -> None:
        self.waiting_for_finger = False
        if key == "0":
            for servo in self.config["servos"].values():
                if servo.get("channel") == self.channel:
                    servo.update(channel=None, open_us=None, closed_us=None)
            self.save(self.config)
            self.message = f"Channel {self.channel} is not part of the hand"
            return
        if key not in "123456" or len(key) != 1:
            self.message = "Cancelled. Press N then 1-6 (or 0)."
            return
        finger = VALUE_NAMES[int(key) - 1]
        for name, servo in self.config["servos"].items():
            if servo.get("channel") == self.channel and name != finger:
                servo.update(channel=None, open_us=None, closed_us=None)
        servo = self.config["servos"][finger]
        if servo.get("channel") != self.channel:
            servo.update(channel=self.channel, open_us=None, closed_us=None)
        self.save(self.config)
        self.message = f"Channel {self.channel} moves the {LABELS[finger]}. Now find OPEN (O) and CLOSED (C)."

    def _save_limit(self, which: str) -> None:
        finger = self.finger_on_channel()
        if finger is None:
            self.message = "First say which finger this channel moves: N then 1-6"
            return
        if not self.powered:
            self.message = "Power the servo and move it to the position first"
            return
        servo = self.config["servos"][finger]
        other = servo.get("closed_us" if which == "open_us" else "open_us")
        if other and abs(other - self.pulse) < 100:
            self.message = "Open and closed are less than 100 us apart: move further first"
            return
        servo[which] = self.pulse
        self.save(self.config)
        self.message = f"Saved {LABELS[finger]} {'OPEN' if which == 'open_us' else 'CLOSED'} = {self.pulse} us"

    # --- Input ---
    def handle_key(self, key: str) -> bool:
        """Apply one key. Returns False when the user wants to quit."""
        if self.waiting_for_finger:
            self._assign(key)
            return True
        k = key.lower()
        if k == "q":
            return False
        if key == "]":
            self._select(self.channel + 1)
        elif key == "[":
            self._select(self.channel - 1)
        elif key == "right":
            self._move(SMALL_STEP)
        elif key == "left":
            self._move(-SMALL_STEP)
        elif key == "up":
            self._move(BIG_STEP)
        elif key == "down":
            self._move(-BIG_STEP)
        elif key == " ":
            self.powered = False
            self.message = "Servo off (limp)"
        elif k == "n":
            self.waiting_for_finger = True
            self.message = "Which finger? 1 thumb bend, 2 thumb swing, 3 index, 4 middle, 5 ring, 6 pinky, 0 none"
        elif k == "o":
            self._save_limit("open_us")
        elif k == "c":
            self._save_limit("closed_us")
        return True

    def pulses(self) -> list[int]:
        out = [0] * CHANNELS
        if self.powered:
            out[self.channel] = self.pulse
        return out

    def status_line(self) -> str:
        finger = self.finger_on_channel()
        servo = self.config["servos"].get(finger, {}) if finger else {}
        position = f"{self.pulse} us" if self.powered else "off"
        limits = f"open={servo.get('open_us') or '-'} closed={servo.get('closed_us') or '-'}" if finger else ""
        return (f"Ch {self.channel:2d} [{LABELS[finger] if finger else 'not assigned':>11}] {position:>8}  "
                f"{limits}  {self.message}")


def summary(config: dict) -> str:
    lines = ["Finger        Channel  Open   Closed"]
    for name in VALUE_NAMES:
        s = config["servos"][name]
        ch = "-" if s.get("channel") is None else s["channel"]
        lines.append(f"{LABELS[name]:12s}  {ch!s:>7}  {s.get('open_us') or '-'!s:>5}  {s.get('closed_us') or '-'!s:>6}")
    return "\n".join(lines)


def _read_key() -> str | None:
    import msvcrt  # Windows keyboard input
    if not msvcrt.kbhit():
        return None
    ch = msvcrt.getwch()
    if ch in ("\x00", "\xe0"):  # arrow keys come as two characters
        return {"H": "up", "P": "down", "K": "left", "M": "right"}.get(msvcrt.getwch())
    if ch == "\x03":
        raise KeyboardInterrupt
    return ch


def main() -> None:
    config = load_config()
    link = RobotLink(config["esp32_address"], config["esp32_port"])
    print(__doc__)
    print("Looking for the robot ...")
    if not link.wait_for_robot():
        print("The robot is not answering. Check that:\n"
              "  - the laptop is joined to the RobotHand Wi-Fi network\n"
              "  - the ESP32 is powered (its blue LED blinks)")
        sys.exit(1)
    if not link.servo_board_found():
        print("The robot answers but cannot find its servo board (blue LED blinks fast).\n"
              "Check the GND, 3V3->VCC, GPIO21->SDA and GPIO22->SCL wires.")
        sys.exit(1)
    print("Robot connected.\n")
    print(summary(config) + "\n")

    cal = Calibrator(config, save_config)
    last_ping = 0.0
    try:
        while True:
            key = _read_key()
            if key is not None and not cal.handle_key(key):
                break
            link.send(cal.pulses())
            now = time.monotonic()
            if now - last_ping > 1.0:
                link.ping()
                last_ping = now
            link.check_replies()
            line = cal.status_line() if link.connected() else "Lost contact with the robot ..."
            print("\r" + line[:118].ljust(118), end="", flush=True)
            time.sleep(0.05)
    except KeyboardInterrupt:
        pass
    finally:
        link.all_off()
        print("\n\nAll servos off. Saved settings:\n")
        print(summary(config))


if __name__ == "__main__":
    main()
