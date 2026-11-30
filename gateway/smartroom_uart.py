"""UART worker for the Smart Room gateway.

Keeps the proven framing of the original CLI script (byte-by-byte LF framing,
240 byte guard, UUID request ids, 1 s retry interval, 3 s timeout, strict ACK
matching) but runs in its own thread and talks to DeviceManager via callbacks.

Run `python smartroom_uart.py --list` to list serial ports.
"""
import json
import logging
import queue
import threading
import time

import serial
from serial.tools import list_ports

TARGETS = ("fan", "pump", "lamp")
_log = logging.getLogger("smartroom.uart")


def encode_frame(request, max_bytes=240):
    """Serialize one request as a compact ASCII JSON line, enforcing the size guard."""
    data = json.dumps(request, separators=(",", ":"), ensure_ascii=True).encode("ascii")
    if len(data) > max_bytes:
        raise ValueError(f"UART frame is {len(data)} bytes, limit is {max_bytes}")
    return data + b"\n"


def valid_state(state):
    return isinstance(state, dict) and all(type(state.get(k)) is bool for k in TARGETS)


def list_serial_ports():
    ports = list(list_ports.comports())
    if not ports:
        print("No serial ports found.")
    for port in ports:
        print(port.device, port.description)


class UartWorker(threading.Thread):
    def __init__(self, config, manager, logger, on_fatal=None):
        super().__init__(name="uart-worker", daemon=True)
        self.cfg = config
        self.manager = manager
        self.logger = logger
        self.on_fatal = on_fatal
        self._outbox = queue.Queue()
        self._halt = threading.Event()
        self._current = None
        self._sent_at = 0.0
        self._attempt = 0

    # ------------------------------------------------------------ public API
    def submit(self, request):
        """Queue an RPC request (thread-safe, never blocks)."""
        self._outbox.put(request)

    def stop(self):
        self._halt.set()

    # -------------------------------------------------------------- lifecycle
    def run(self):
        reported_down = False
        while not self._halt.is_set():
            try:
                port = serial.Serial(self.cfg.SERIAL_PORT, self.cfg.BAUD_RATE,
                                     timeout=0.05, write_timeout=1)
            except (serial.SerialException, OSError) as error:
                if not reported_down:
                    self.logger.log("SERIAL", f"Cannot open {self.cfg.SERIAL_PORT}: {error}", "ERROR")
                    reported_down = True
                self.manager.set_bridge_connected(False)
                self._fail_all("bridge_disconnected")
                if not self.cfg.SERIAL_RECONNECT:
                    self._fatal()
                    return
                self._halt.wait(self.cfg.SERIAL_RECONNECT_SEC)
                continue

            reported_down = False
            try:
                with port:
                    self._serve(port)
            except (serial.SerialException, OSError) as error:
                self.logger.log("SERIAL", f"Serial error on {self.cfg.SERIAL_PORT}: {error}", "ERROR")
                reported_down = True
            self.manager.set_bridge_connected(False)
            self._fail_all("bridge_disconnected")
            if self._halt.is_set():
                return
            if not self.cfg.SERIAL_RECONNECT:
                self._fatal()
                return
            self._halt.wait(self.cfg.SERIAL_RECONNECT_SEC)

    def _fatal(self):
        if self.on_fatal:
            self.on_fatal()

    def _fail_all(self, reason):
        if self._current:
            self.manager.on_send_failed(self._current["request_id"], reason)
            self._current = None
        while True:
            try:
                request = self._outbox.get_nowait()
            except queue.Empty:
                return
            self.manager.on_send_failed(request["request_id"], reason)

    # --------------------------------------------------------------- main loop
    def _serve(self, port):
        port.reset_input_buffer()
        self.manager.set_bridge_connected(True, port.port)
        port.write(b"\n")  # ask the bridge to report its state
        line = bytearray()
        discard = False
        while not self._halt.is_set():
            data = port.read(min(512, port.in_waiting or 1))
            now = time.monotonic()
            self._tick(port, now)
            for byte in data:
                if byte == 10:
                    if not discard and len(line.rstrip(b"\r")) <= self.cfg.MAX_LINE_BYTES:
                        self._receive(bytes(line))
                    line.clear()
                    discard = False
                elif len(line) >= self.cfg.MAX_LINE_BYTES + 1:
                    discard = True
                elif not discard:
                    line.append(byte)
            self._start_next(port, time.monotonic())

    def _write(self, port, request):
        data = encode_frame(request, self.cfg.MAX_LINE_BYTES)
        if port.write(data) != len(data):
            raise serial.SerialException("Short write on UART line")

    def _start_next(self, port, now):
        if self._current is not None:
            return
        try:
            request = self._outbox.get_nowait()
        except queue.Empty:
            return
        self._current = request
        self._sent_at = now
        self._attempt = 1
        self._write(port, request)

    def _tick(self, port, now):
        if self._current is None:
            return
        elapsed = now - self._sent_at
        if elapsed >= self.cfg.RPC_TIMEOUT_SEC:
            request_id = self._current["request_id"]
            self._current = None
            self.manager.on_timeout(request_id)
        elif (self._attempt < self.cfg.RPC_MAX_RETRIES
              and elapsed >= self._attempt * self.cfg.RETRY_INTERVAL_SEC):
            self._attempt += 1
            self._write(port, self._current)  # same request_id on purpose

    # ---------------------------------------------------------------- receiving
    def _receive(self, raw):
        try:
            msg = json.loads(raw.decode("utf-8"))
        except (UnicodeError, ValueError, RecursionError):
            return
        if (not isinstance(msg, dict) or msg.get("v") != 1
                or msg.get("device_id") != self.cfg.DEFAULT_DEVICE_ID):
            return
        kind = msg.get("type")
        if kind == "telemetry" and valid_state(msg):
            self.manager.on_telemetry(msg)
        elif kind == "event":
            self.manager.on_event(msg)
        elif kind == "ack" and self._current and msg.get("request_id") == self._current["request_id"]:
            params = self._current["params"]
            state = msg.get("state")
            if msg.get("status") == "error":
                pass
            elif not (msg.get("status") == "ok" and valid_state(state)
                      and state[params["target"]] == params["value"]):
                return  # not the ACK we are waiting for: keep retrying
            request, self._current = self._current, None
            self.manager.on_ack(msg, request)


if __name__ == "__main__":
    list_serial_ports()
