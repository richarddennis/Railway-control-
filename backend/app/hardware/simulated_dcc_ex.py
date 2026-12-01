"""Simulated DCC-EX command station.

Speaks the DCC-EX native command protocol dialect (<...> commands) into a
command log, with configurable latency, acknowledgements, connection state
and fault injection (dropped commands, failed turnout throws).
No real DCC hardware is touched.
"""
from __future__ import annotations

import random
import time
from dataclasses import dataclass, field
from typing import Any, Optional

from .base import CommandStation, CommandAck


@dataclass
class SimFaults:
    drop_probability: float = 0.0       # chance a command is lost
    failed_turnouts: set[int] = field(default_factory=set)  # accessory addresses
    disconnected: bool = False


class SimulatedDCCEX(CommandStation):
    def __init__(self, latency_s: float = 0.0):
        self._connected = False
        self.latency_s = latency_s
        self.faults = SimFaults()
        self.command_log: list[dict[str, Any]] = []
        self.track_power_on = True
        self.stats = {"sent": 0, "acked": 0, "dropped": 0, "failed": 0}

    # -- connection ------------------------------------------------------
    def connect(self) -> bool:
        self._connected = True
        self.faults.disconnected = False
        return True

    def disconnect(self) -> None:
        self._connected = False

    def is_connected(self) -> bool:
        return self._connected and not self.faults.disconnected

    # -- internal ---------------------------------------------------------
    def _dispatch(self, opcode: str, raw: str) -> CommandAck:
        if not self.is_connected():
            self.stats["failed"] += 1
            return CommandAck(False, opcode, "command station disconnected")
        if self.latency_s:
            time.sleep(self.latency_s)
        self.stats["sent"] += 1
        if random.random() < self.faults.drop_probability:
            self.stats["dropped"] += 1
            self.command_log.append({"ts": time.time(), "raw": raw, "acked": False})
            return CommandAck(False, opcode, "command lost (simulated fault)")
        self.stats["acked"] += 1
        self.command_log.append({"ts": time.time(), "raw": raw, "acked": True})
        if len(self.command_log) > 5000:
            self.command_log = self.command_log[-2500:]
        return CommandAck(True, opcode, "OK")

    # -- CommandStation API -------------------------------------------------
    def set_throttle(self, dcc_address: int, step: int, direction: int) -> CommandAck:
        # DCC-EX native: <t REGISTER CAB SPEED DIR>; using <t CAB SPEED DIR> simplified
        return self._dispatch("throttle", f"<t {dcc_address} {step} {1 if direction >= 0 else 0}>")

    def set_function(self, dcc_address: int, function: int, on: bool) -> CommandAck:
        return self._dispatch("function", f"<F {dcc_address} {function} {1 if on else 0}>")

    def set_turnout(self, accessory_address: int, thrown: bool) -> CommandAck:
        if accessory_address in self.faults.failed_turnouts:
            self.stats["failed"] += 1
            self.command_log.append({"ts": time.time(),
                                     "raw": f"<T {accessory_address} {1 if thrown else 0}>",
                                     "acked": False})
            return CommandAck(False, "turnout",
                              f"turnout {accessory_address} failed to respond")
        return self._dispatch("turnout", f"<T {accessory_address} {1 if thrown else 0}>")

    def accessory(self, address: int, active: bool) -> CommandAck:
        return self._dispatch("accessory", f"<a {address} {1 if active else 0}>")

    def emergency_stop(self) -> CommandAck:
        return self._dispatch("estop", "<!>")

    def track_power(self, on: bool) -> CommandAck:
        ack = self._dispatch("power", f"<{1 if on else 0}>")
        if ack.ok:
            self.track_power_on = on
        return ack

    # -- fault injection -----------------------------------------------------
    def inject_turnout_failure(self, accessory_address: int, failed: bool = True) -> None:
        if failed:
            self.faults.failed_turnouts.add(accessory_address)
        else:
            self.faults.failed_turnouts.discard(accessory_address)

    def simulate_disconnect(self, disconnected: bool = True) -> None:
        self.faults.disconnected = disconnected

    def status(self) -> dict[str, Any]:
        return {
            "type": "simulated-dcc-ex",
            "connected": self.is_connected(),
            "track_power": self.track_power_on,
            "stats": dict(self.stats),
            "faults": {
                "drop_probability": self.faults.drop_probability,
                "failed_turnouts": sorted(self.faults.failed_turnouts),
                "disconnected": self.faults.disconnected,
            },
        }
