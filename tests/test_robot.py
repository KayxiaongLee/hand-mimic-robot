"""Checks for the laptop side of the robot link, using a simulated ESP32."""

import json
import socket
import sys
import threading
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "robot"))
sys.path.insert(0, str(ROOT / "tests"))

from calibrate_servos import Calibrator  # noqa: E402
from fake_esp32 import FakeESP32  # noqa: E402
from servo_bridge import run_bridge  # noqa: E402
from servo_link import (  # noqa: E402
    SAFE_MAX_US,
    RobotLink,
    SlewLimiter,
    default_config,
    format_command,
    ready_servos,
    values_to_pulses,
)


def two_finger_config(port=4210):
    c = default_config()
    c["esp32_address"], c["esp32_port"] = "127.0.0.1", port
    c["servos"]["index"].update(channel=3, open_us=1000, closed_us=2000)
    c["servos"]["middle"].update(channel=5, open_us=2000, closed_us=1000)  # mounted the other way round
    c["servos"]["ring"].update(channel=7, open_us=1200)                    # not finished calibrating
    return c


@pytest.fixture
def esp():
    fake = FakeESP32()
    yield fake
    fake.close()


# --- Mapping ---------------------------------------------------------------------

def test_uncalibrated_servos_are_never_driven():
    c = two_finger_config()
    assert set(ready_servos(c)) == {"index", "middle"}
    assert values_to_pulses({"ring": 1.0, "pinky": 1.0}, c)[7] == 0
    assert values_to_pulses({}, default_config()) == [0] * 16


def test_values_map_between_open_and_closed():
    c = two_finger_config()
    p = values_to_pulses({"index": 0.5, "middle": 0.25}, c)
    assert p[3] == 1500
    assert p[5] == 1750  # reversed servo: 0.25 closed is near its open end (2000)


def test_values_outside_0_to_1_stay_within_limits():
    c = two_finger_config()
    p = values_to_pulses({"index": 7.0, "middle": -3.0}, c)
    assert p[3] == 2000 and p[5] == 2000


def test_speed_limit():
    s = SlewLimiter(max_us_per_second=1000)
    assert s.step([1500] + [0] * 15, 0.02)[0] == 1500   # from limp: goes straight there
    assert s.step([2000] + [0] * 15, 0.02)[0] == 1520   # then at most 1000 us/s
    assert s.step([0] * 16, 0.02)[0] == 0               # switching off is immediate


def test_command_format_has_16_widths():
    msg = format_command([1500] + [0] * 15).decode()
    assert msg.startswith("S ") and len(msg.split()) == 17


# --- Link to the (simulated) ESP32 ---------------------------------------------------

def test_link_finds_robot(esp):
    link = RobotLink("127.0.0.1", esp.port)
    assert link.wait_for_robot(timeout=1.0)
    assert link.servo_board_found()


def test_link_reports_missing_servo_board():
    fake = FakeESP32(servo_board_present=False)
    try:
        link = RobotLink("127.0.0.1", fake.port)
        assert link.wait_for_robot(timeout=1.0)
        assert not link.servo_board_found()
    finally:
        fake.close()


def test_link_reports_no_robot():
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()  # nothing listening on this port now
    assert not RobotLink("127.0.0.1", port).wait_for_robot(timeout=0.5)


# --- Bridge end to end -------------------------------------------------------------

def test_bridge_follows_tracker_and_switches_off(esp):
    config = two_finger_config(esp.port)
    config["max_speed_us_per_second"] = 2500
    listen_port = 5097
    t = threading.Thread(target=run_bridge, args=(config, listen_port, 2.0, True))
    t.start()
    time.sleep(0.3)
    assert esp.pulses == [0] * 16, "servos stay off until a hand is seen"

    tracker = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)

    def send(hand, values=None):
        tracker.sendto(json.dumps({"t": 0, "hand": hand, "values": values}).encode(), ("127.0.0.1", listen_port))

    send(True, {"index": 1.0, "middle": 0.0})
    time.sleep(0.3)
    assert esp.pulses[3] == 2000 and esp.pulses[5] == 2000
    assert esp.pulses[7] == 0, "half-calibrated ring finger is left off"

    mark = time.monotonic()
    send(True, {"index": 0.0, "middle": 0.0})
    time.sleep(0.6)
    moves = [p[3] for when, p in esp.history if when >= mark]
    steps = [abs(b - a) for a, b in zip(moves, moves[1:])]
    assert esp.pulses[3] == 1000, "index reached open"
    assert max(steps) <= 2500 * 0.05, "never jumps faster than the speed limit"

    send(False)
    time.sleep(0.2)
    assert esp.pulses[3] == 1000, "hand out of view: holds the pose"

    t.join()
    time.sleep(0.1)
    assert esp.pulses == [0] * 16, "all servos off when the bridge stops"


# --- Calibration tool ----------------------------------------------------------------

def test_calibration_walkthrough():
    config = default_config()
    saves = []
    cal = Calibrator(config, lambda c: saves.append(json.dumps(c)))
    assert cal.pulses() == [0] * 16, "nothing powered at start"

    cal.handle_key("]")
    assert cal.channel == 1 and cal.pulses() == [0] * 16
    cal.handle_key("right")
    assert cal.pulses()[1] == 1500, "first press powers at the middle without moving"
    cal.handle_key("right")
    cal.handle_key("up")
    assert cal.pulses()[1] == 1560

    cal.handle_key("o")
    assert config["servos"]["index"]["open_us"] is None, "cannot save before naming the finger"
    cal.handle_key("n")
    cal.handle_key("3")
    assert config["servos"]["index"]["channel"] == 1
    cal.handle_key("o")
    assert config["servos"]["index"]["open_us"] == 1560

    cal.handle_key("up")
    cal.handle_key("c")
    assert config["servos"]["index"]["closed_us"] is None, "refuses limits under 100 us apart"
    for _ in range(9):
        cal.handle_key("up")
    cal.handle_key("c")
    assert config["servos"]["index"]["closed_us"] == 2060
    assert saves, "settings are saved as you go"

    cal.handle_key("[")
    assert cal.channel == 0 and cal.pulses() == [0] * 16, "changing channel switches the old one off"
    cal.handle_key("]")
    cal.handle_key("right")
    assert cal.pulses()[1] == 1560, "a calibrated channel starts at its open position"

    for _ in range(40):
        cal.handle_key("up")
    assert cal.pulses()[1] <= SAFE_MAX_US

    cal.handle_key(" ")
    assert cal.pulses() == [0] * 16
    cal.handle_key("n")
    cal.handle_key("0")
    assert config["servos"]["index"]["channel"] is None
    assert cal.handle_key("q") is False
