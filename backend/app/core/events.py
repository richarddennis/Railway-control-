"""Operational event log: in-memory ring buffer + subscribers + persistence."""
from __future__ import annotations

import time
import uuid
from collections import deque
from dataclasses import dataclass, field, asdict
from typing import Any, Callable, Optional


@dataclass
class Event:
    id: str
    ts: float
    level: str          # debug | info | warning | critical
    source: str         # simulation | interlocking | hardware | api | auth | system
    message: str
    context: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


class EventLog:
    def __init__(self, capacity: int = 2000):
        self._buf: deque[Event] = deque(maxlen=capacity)
        self._subs: list[Callable[[Event], None]] = []
        self._persist: Optional[Callable[[Event], None]] = None

    def subscribe(self, fn: Callable[[Event], None]) -> None:
        self._subs.append(fn)

    def set_persister(self, fn: Callable[[Event], None]) -> None:
        self._persist = fn

    def emit(self, level: str, source: str, message: str,
             context: Optional[dict[str, Any]] = None) -> Event:
        ev = Event(id=uuid.uuid4().hex[:12], ts=time.time(), level=level,
                   source=source, message=message, context=context or {})
        self._buf.append(ev)
        if self._persist:
            try:
                self._persist(ev)
            except Exception:
                pass
        for fn in list(self._subs):
            try:
                fn(ev)
            except Exception:
                pass
        return ev

    def recent(self, limit: int = 200, level: Optional[str] = None) -> list[dict[str, Any]]:
        events = list(self._buf)
        if level:
            order = {"debug": 0, "info": 1, "warning": 2, "critical": 3}
            events = [e for e in events if order.get(e.level, 1) >= order.get(level, 0)]
        return [e.to_dict() for e in events[-limit:]]
