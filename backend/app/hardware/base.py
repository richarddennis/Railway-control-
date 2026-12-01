"""Hardware abstraction layer.

All hardware-facing commands flow through :class:`CommandStation`.  The
simulated DCC-EX implementation satisfies the interface today; a physical
DCC-EX serial/TCP implementation can replace it without touching the rest
of the application.
"""
from __future__ import annotations

import abc
from dataclasses import dataclass, field
from typing import Any, Optional


@dataclass
class CommandAck:
    ok: bool
    opcode: str
    detail: str = ""


class CommandStation(abc.ABC):
    """Interface to a DCC command station (simulated or physical)."""

    @abc.abstractmethod
    def connect(self) -> bool: ...

    @abc.abstractmethod
    def disconnect(self) -> None: ...

    @abc.abstractmethod
    def is_connected(self) -> bool: ...

    @abc.abstractmethod
    def set_throttle(self, dcc_address: int, step: int, direction: int) -> CommandAck: ...

    @abc.abstractmethod
    def set_function(self, dcc_address: int, function: int, on: bool) -> CommandAck: ...

    @abc.abstractmethod
    def set_turnout(self, accessory_address: int, thrown: bool) -> CommandAck: ...

    @abc.abstractmethod
    def accessory(self, address: int, active: bool) -> CommandAck: ...

    @abc.abstractmethod
    def emergency_stop(self) -> CommandAck: ...

    @abc.abstractmethod
    def track_power(self, on: bool) -> CommandAck: ...

    @abc.abstractmethod
    def status(self) -> dict[str, Any]: ...
