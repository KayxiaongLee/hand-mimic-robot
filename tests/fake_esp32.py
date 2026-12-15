"""A stand-in for the ESP32 servo controller, for testing the laptop side without hardware.

Follows the same rules as firmware/robot_hand_esp32/robot_hand_esp32.ino:
PING -> PONG; "S" + 16 widths, 0 or outside 500..2500 = off; short messages ignored;
all off after 1 s without an "S".
"""

import socket
import threading
import time


class FakeESP32:
    def __init__(self, servo_board_present: bool = True):
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.sock.bind(("127.0.0.1", 0))
        self.sock.settimeout(0.05)
        self.port = self.sock.getsockname()[1]
        self.board = servo_board_present
        self.pulses = [0] * 16
        self.history = []          # (time, pulses) for every accepted "S"
        self.last_command = 0.0
        self._stop = False
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()

    def _run(self):
        while not self._stop:
            try:
                data, addr = self.sock.recvfrom(256)
            except socket.timeout:
                data = None
            except OSError:
                break
            if data == b"PING" or (data and data.startswith(b"PING")):
                self.sock.sendto(b"PONG robot-hand 1" + (b"" if self.board else b" NO-PCA9685"), addr)
            elif data and data[:1] == b"S" and self.board:
                parts = data[1:].split()
                if len(parts) >= 16:
                    vals = [int(p) for p in parts[:16]]
                    self.pulses = [v if 500 <= v <= 2500 else 0 for v in vals]
                    self.history.append((time.monotonic(), list(self.pulses)))
                    self.last_command = time.monotonic()
            if any(self.pulses) and time.monotonic() - self.last_command > 1.0:
                self.pulses = [0] * 16

    def close(self):
        self._stop = True
        self._thread.join(timeout=1)
        self.sock.close()
