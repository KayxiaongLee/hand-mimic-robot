"""Talking to the ESP32 servo controller, and turning finger values into servo pulses.

The ESP32 (firmware/robot_hand_esp32) listens on UDP port 4210 of its own Wi-Fi
network ("RobotHand", address 192.168.4.1) for:
    "PING"             -> replies "PONG robot-hand 1"
    "S p0 p1 ... p15"  -> pulse width in microseconds per channel, 0 = off (limp)
If it hears no "S" for 1 second it switches every servo off.

Servo settings (which channel moves which finger, and its open and closed
pulse widths) live in robot/servo_config.json, filled in by calibrate_servos.py.
"""

from __future__ import annotations

import json
import socket
import time
from pathlib import Path

CHANNELS = 16
VALUE_NAMES = ["thumb_curl", "thumb_swing", "index", "middle", "ring", "pinky"]
LABELS = {
    "thumb_curl": "thumb bend", "thumb_swing": "thumb swing", "index": "index",
    "middle": "middle", "ring": "ring", "pinky": "pinky",
}
CONFIG_PATH = Path(__file__).resolve().parent / "servo_config.json"

# The ESP32 refuses anything outside 500..2500 us. The calibration tool stays
# a little inside that.
SAFE_MIN_US, SAFE_MAX_US = 600, 2400


def default_config() -> dict:
    return {
        "esp32_address": "192.168.4.1",
        "esp32_port": 4210,
        "max_speed_us_per_second": 2500,
        "servos": {n: {"channel": None, "open_us": None, "closed_us": None} for n in VALUE_NAMES},
    }


def load_config(path: Path = CONFIG_PATH) -> dict:
    config = default_config()
    if path.exists():
        saved = json.loads(path.read_text())
        config.update({k: v for k, v in saved.items() if k != "servos"})
        for name, servo in saved.get("servos", {}).items():
            if name in config["servos"]:
                config["servos"][name].update(servo)
    return config


def save_config(config: dict, path: Path = CONFIG_PATH) -> None:
    path.write_text(json.dumps(config, indent=2))


def ready_servos(config: dict) -> dict:
    """Servos with a channel and both limits set; only these are ever driven."""
    return {n: s for n, s in config["servos"].items()
            if s.get("channel") is not None and s.get("open_us") and s.get("closed_us")}


def values_to_pulses(values: dict, config: dict) -> list[int]:
    """Finger values (0 open .. 1 closed) -> 16 pulse widths. Unset channels are 0 (off)."""
    pulses = [0] * CHANNELS
    for name, servo in ready_servos(config).items():
        v = min(1.0, max(0.0, float(values.get(name, 0.0))))
        lo, hi = servo["open_us"], servo["closed_us"]
        pulse = round(lo + v * (hi - lo))
        pulses[servo["channel"]] = max(min(lo, hi), min(max(lo, hi), pulse))
    return pulses


class SlewLimiter:
    """Limits how fast each servo is asked to move, so a glitch in tracking cannot
    slam a finger from open to closed in one step."""

    def __init__(self, max_us_per_second: float):
        self.max_speed = max_us_per_second
        self.current = [0] * CHANNELS

    def step(self, targets: list[int], dt: float) -> list[int]:
        max_step = self.max_speed * dt
        for ch, target in enumerate(targets):
            now = self.current[ch]
            if target == 0 or now == 0:
                self.current[ch] = target  # switching off, or first move after being limp
            else:
                self.current[ch] = round(now + max(-max_step, min(max_step, target - now)))
        return list(self.current)


def format_command(pulses: list[int]) -> bytes:
    return ("S " + " ".join(str(int(p)) for p in pulses)).encode()


class RobotLink:
    """UDP connection to the ESP32."""

    def __init__(self, address: str, port: int):
        self.addr = (address, port)
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.sock.setblocking(False)
        self.last_pong = 0.0
        self.pong_text = ""

    def send(self, pulses: list[int]) -> None:
        try:
            self.sock.sendto(format_command(pulses), self.addr)
        except OSError:
            pass  # not on the robot's Wi-Fi yet: keep trying

    def ping(self) -> None:
        try:
            self.sock.sendto(b"PING", self.addr)
        except OSError:
            pass

    def check_replies(self) -> None:
        while True:
            try:
                data = self.sock.recv(256)
            except (BlockingIOError, ConnectionResetError, OSError):
                return
            if data.startswith(b"PONG"):
                self.last_pong = time.monotonic()
                self.pong_text = data.decode(errors="replace")

    def connected(self, within: float = 3.0) -> bool:
        return time.monotonic() - self.last_pong < within

    def servo_board_found(self) -> bool:
        return self.connected() and "NO-PCA9685" not in self.pong_text

    def wait_for_robot(self, timeout: float = 3.0) -> bool:
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            self.ping()
            time.sleep(0.2)
            self.check_replies()
            if self.connected():
                return True
        return False

    def all_off(self) -> None:
        for _ in range(3):  # UDP can drop a packet; say it a few times
            self.send([0] * CHANNELS)
            time.sleep(0.02)
