"""Makes the robot hand follow the tracker (Phase 4).

Listens for the finger values hand_tracker.py sends, turns them into servo
positions using robot/servo_config.json, and sends them to the ESP32.

Run from the project folder, with the laptop joined to the "RobotHand" Wi-Fi:
    .venv\\Scripts\\python robot\\servo_bridge.py

Behaviour:
  - Only servos that have been calibrated (calibrate_servos.py) are moved.
  - Servos are never sent outside their calibrated open..closed range.
  - Speed is limited, so a tracking glitch cannot slam a finger shut.
  - Hand out of view: the robot holds its last pose.
  - Tracker stopped: after 3 seconds every servo is switched off (limp).
  - Ctrl+C: every servo is switched off.
"""

from __future__ import annotations

import argparse
import json
import socket
import time
from pathlib import Path

from servo_link import (
    CONFIG_PATH,
    LABELS,
    RobotLink,
    SlewLimiter,
    load_config,
    ready_servos,
    values_to_pulses,
)

LISTEN_PORT = 5007         # hand_tracker.py sends here
SEND_RATE_HZ = 50
TRACKER_TIMEOUT = 3.0      # seconds of silence before the servos are switched off


def run_bridge(config: dict, listen_port: int = LISTEN_PORT, run_seconds: float | None = None,
               quiet: bool = False) -> None:
    servos = ready_servos(config)
    say = (lambda *a, **k: None) if quiet else print
    if not servos:
        say("No servos are calibrated yet. Run robot\\calibrate_servos.py first.")
        return
    say("Driving: " + ", ".join(f"{LABELS[n]} (channel {s['channel']})" for n, s in servos.items()))

    listener = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    listener.bind(("127.0.0.1", listen_port))
    listener.setblocking(False)
    link = RobotLink(config["esp32_address"], config["esp32_port"])
    limiter = SlewLimiter(config["max_speed_us_per_second"])

    targets = [0] * 16       # all limp until the first hand is seen
    last_tracker = None
    last_ping = 0.0
    last_status = ""
    start = last_tick = time.monotonic()
    try:
        while run_seconds is None or time.monotonic() - start < run_seconds:
            now = time.monotonic()
            newest = None
            while True:
                try:
                    newest = listener.recv(4096)
                except (BlockingIOError, ConnectionResetError):
                    break
            if newest is not None:
                last_tracker = now
                try:
                    msg = json.loads(newest)
                except ValueError:
                    msg = {}
                if msg.get("hand") and msg.get("values"):
                    targets = values_to_pulses(msg["values"], config)
                # hand out of view: keep the old targets (hold the pose)
            if last_tracker is not None and now - last_tracker > TRACKER_TIMEOUT:
                targets = [0] * 16
                last_tracker = None

            pulses = limiter.step(targets, now - last_tick)
            last_tick = now
            link.send(pulses)

            if now - last_ping > 1.0:
                link.ping()
                last_ping = now
            link.check_replies()
            if not link.connected():
                status = "Robot not answering: is the laptop on the RobotHand Wi-Fi, and the ESP32 powered?"
            elif not link.servo_board_found():
                status = "Robot answers, but its servo board is missing: check the 4 wires to the PCA9685 (GND, 3V3->VCC, GPIO21->SDA, GPIO22->SCL)"
            elif last_tracker is None:
                status = "Robot connected. Waiting for the tracker (servos off)"
            else:
                status = "Robot connected and following the tracker"
            if status != last_status:
                say(status)
                last_status = status
            time.sleep(max(0.0, 1 / SEND_RATE_HZ - (time.monotonic() - now)))
    except KeyboardInterrupt:
        pass
    finally:
        link.all_off()
        listener.close()
        say("All servos switched off.")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--config", type=Path, default=CONFIG_PATH)
    args = parser.parse_args()
    run_bridge(load_config(args.config))


if __name__ == "__main__":
    main()
