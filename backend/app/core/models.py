"""Core railway data model.

Coordinate system: millimetres on the physical model railway (OO gauge).
Layout geometry is a graph of elements (track segments and turnouts) whose
endpoints ("ports") are joined when they share the same coordinate (snapped
to a grid).  Blocks are detection sections: a set of elements sharing a
``block_id``.  Signals sit on element boundaries and face a direction of
travel.  Routes are named paths through blocks with required point positions.
"""
from __future__ import annotations

import math
import time
from dataclasses import dataclass, field, asdict
from enum import Enum
from typing import Any, Optional

# ---------------------------------------------------------------------------
# Constants

OO_SCALE = 76.0                    # OO gauge scale ratio
MM_PER_INCH = 25.4
REAL_MPH_TO_MODEL_MM_S = 447.04 / OO_SCALE   # 1 real mph -> model mm/s
SNAP_MM = 2.0                      # endpoint snap tolerance for connectivity


def scale_mph_to_mm_s(mph: float) -> float:
    """Convert a scale speed (mph of the real railway) to model mm/s."""
    return mph * REAL_MPH_TO_MODEL_MM_S


def mm_s_to_scale_mph(v: float) -> float:
    return v / REAL_MPH_TO_MODEL_MM_S


def coord_key(x: float, y: float) -> tuple[int, int]:
    return (int(round(x / SNAP_MM)), int(round(y / SNAP_MM)))


def polyline_length(points: list[list[float]]) -> float:
    total = 0.0
    for i in range(1, len(points)):
        dx = points[i][0] - points[i - 1][0]
        dy = points[i][1] - points[i - 1][1]
        total += math.hypot(dx, dy)
    return total


# ---------------------------------------------------------------------------
# Layout elements

class PointPosition(str, Enum):
    NORMAL = "normal"      # straight / closed
    REVERSE = "reverse"    # diverging / thrown


class SignalAspect(str, Enum):
    RED = "red"
    YELLOW = "yellow"
    DOUBLE_YELLOW = "double_yellow"
    GREEN = "green"


ASPECT_ORDER = {
    SignalAspect.RED: 0,
    SignalAspect.YELLOW: 1,
    SignalAspect.DOUBLE_YELLOW: 2,
    SignalAspect.GREEN: 3,
}


@dataclass
class TrackSegment:
    """A straight or curved piece of track between two endpoints."""
    id: str
    name: str = ""
    ax: float = 0.0
    ay: float = 0.0
    bx: float = 0.0
    by: float = 0.0
    via: list[list[float]] = field(default_factory=list)  # interior points (curves)
    length_mm: float = 0.0          # 0 -> derived from geometry
    block_id: Optional[str] = None
    gradient: float = 0.0           # permille, positive = uphill a->b
    kind: str = "track"             # track | station | siding  (visual + metadata)
    platform: str = ""              # station platform name, if any

    kind_field: str = field(default="segment", init=False)

    def __post_init__(self) -> None:
        if self.length_mm <= 0:
            self.length_mm = max(polyline_length(self.polyline()), 1.0)

    def polyline(self) -> list[list[float]]:
        return [[self.ax, self.ay], *self.via, [self.bx, self.by]]

    def ports(self) -> dict[str, tuple[float, float]]:
        return {"a": (self.ax, self.ay), "b": (self.bx, self.by)}

    def to_dict(self) -> dict[str, Any]:
        d = asdict(self)
        d["element"] = "segment"
        return d

    @staticmethod
    def from_dict(d: dict[str, Any]) -> "TrackSegment":
        d = {k: v for k, v in d.items() if k not in ("element", "kind_field")}
        return TrackSegment(**d)


@dataclass
class Turnout:
    """A point (turnout) with a heel and two branches."""
    id: str
    name: str = ""
    hx: float = 0.0
    hy: float = 0.0               # heel (facing) endpoint
    nx: float = 0.0
    ny: float = 0.0               # normal branch endpoint
    rx: float = 0.0
    ry: float = 0.0               # reverse (diverging) branch endpoint
    position: str = PointPosition.NORMAL.value
    length_normal_mm: float = 120.0
    length_reverse_mm: float = 140.0
    block_id: Optional[str] = None
    failed: bool = False          # hardware fault: cannot move
    locked_by: Optional[str] = None   # route id holding the lock
    accessory_address: int = 0    # DCC accessory address for real hardware

    def ports(self) -> dict[str, tuple[float, float]]:
        return {"heel": (self.hx, self.hy), "normal": (self.nx, self.ny),
                "reverse": (self.rx, self.ry)}

    def branch_length(self, branch: str) -> float:
        return self.length_normal_mm if branch == "normal" else self.length_reverse_mm

    def to_dict(self) -> dict[str, Any]:
        d = asdict(self)
        d["element"] = "turnout"
        return d

    @staticmethod
    def from_dict(d: dict[str, Any]) -> "Turnout":
        d = {k: v for k, v in d.items() if k != "element"}
        return Turnout(**d)


@dataclass
class Signal:
    """Lineside signal guarding movement across an element boundary.

    ``element``/``port`` identify the boundary the signal stands at; a train
    *leaving* that element through that port passes this signal.
    """
    id: str
    name: str = ""
    element_id: str = ""
    port: str = "b"
    aspect: str = SignalAspect.RED.value
    x: float = 0.0                # display hint (derived from boundary if 0)
    y: float = 0.0

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @staticmethod
    def from_dict(d: dict[str, Any]) -> "Signal":
        return Signal(**d)


@dataclass
class Route:
    """An interlocked route from an entry signal across blocks and points."""
    id: str
    name: str = ""
    entry_signal_id: str = ""
    blocks: list[str] = field(default_factory=list)          # ordered
    points: dict[str, str] = field(default_factory=dict)     # turnout_id -> position
    active: bool = False
    locked_train_id: Optional[str] = None     # train the route was set for

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @staticmethod
    def from_dict(d: dict[str, Any]) -> "Route":
        return Route(**d)


@dataclass
class Layout:
    name: str = "Untitled layout"
    segments: dict[str, TrackSegment] = field(default_factory=dict)
    turnouts: dict[str, Turnout] = field(default_factory=dict)
    signals: dict[str, Signal] = field(default_factory=dict)
    routes: dict[str, Route] = field(default_factory=dict)
    cameras: list[dict[str, Any]] = field(default_factory=list)

    # -- lookups ---------------------------------------------------------
    def element(self, element_id: str) -> TrackSegment | Turnout | None:
        return self.segments.get(element_id) or self.turnouts.get(element_id)

    def block_ids(self) -> list[str]:
        ids: set[str] = set()
        for s in self.segments.values():
            if s.block_id:
                ids.add(s.block_id)
        for t in self.turnouts.values():
            if t.block_id:
                ids.add(t.block_id)
        return sorted(ids)

    def block_elements(self, block_id: str) -> list[str]:
        out = [s.id for s in self.segments.values() if s.block_id == block_id]
        out += [t.id for t in self.turnouts.values() if t.block_id == block_id]
        return out

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "segments": [s.to_dict() for s in self.segments.values()],
            "turnouts": [t.to_dict() for t in self.turnouts.values()],
            "signals": [s.to_dict() for s in self.signals.values()],
            "routes": [r.to_dict() for r in self.routes.values()],
            "cameras": self.cameras,
        }

    @staticmethod
    def from_dict(d: dict[str, Any]) -> "Layout":
        lay = Layout(name=d.get("name", "Untitled layout"))
        lay.segments = {s["id"]: TrackSegment.from_dict(s) for s in d.get("segments", [])}
        lay.turnouts = {t["id"]: Turnout.from_dict(t) for t in d.get("turnouts", [])}
        lay.signals = {s["id"]: Signal.from_dict(s) for s in d.get("signals", [])}
        lay.routes = {r["id"]: Route.from_dict(r) for r in d.get("routes", [])}
        lay.cameras = list(d.get("cameras", []))
        return lay


# ---------------------------------------------------------------------------
# Locomotives and trains

class LocoType(str, Enum):
    STEAM = "steam"
    DIESEL = "diesel"
    ELECTRIC = "electric"


@dataclass
class LocoProfile:
    """Configurable physics profile for a locomotive / multiple unit."""
    id: str
    name: str = "Loco"
    dcc_address: int = 3
    loco_type: str = LocoType.DIESEL.value
    max_scale_mph: float = 75.0
    accel_rate: float = 6.0          # model mm/s^2 at full power, light engine
    brake_rate: float = 10.0         # service braking mm/s^2
    estop_rate: float = 40.0         # emergency braking mm/s^2
    mass_t: float = 80.0             # scale tonnes, affects load response
    speed_steps: int = 128           # DCC decoder steps (14/28/128)
    num_functions: int = 29          # F0..F28
    length_mm: float = 220.0
    # response shaping: 0 = linear approach, higher = more "momentum" feel
    momentum: float = 1.0

    def max_speed_mm_s(self) -> float:
        return scale_mph_to_mm_s(self.max_scale_mph)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @staticmethod
    def from_dict(d: dict[str, Any]) -> "LocoProfile":
        return LocoProfile(**d)


@dataclass
class Traversal:
    """Record of a train occupying an element: odometer arc -> element."""
    element_id: str
    entry_port: str
    exit_port: str
    start_arc: float        # odometer value at entry end of this element
    trav_len: float         # traversal length across the element

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @staticmethod
    def from_dict(d: dict[str, Any]) -> "Traversal":
        return Traversal(**d)


@dataclass
class Train:
    """A locomotive (optionally a consist) plus rolling stock on the track."""
    id: str
    name: str
    loco_ids: list[str] = field(default_factory=list)   # consist: first = lead
    stock_length_mm: float = 0.0
    load_factor: float = 0.0         # 0 light .. 1 fully loaded
    odometer_mm: float = 0.0
    traversals: list[Traversal] = field(default_factory=list)
    direction: int = 1               # +1 forward, -1 reverse
    pending_direction: Optional[int] = None   # applies once stopped
    throttle_step: int = 0           # commanded DCC step
    speed_mm_s: float = 0.0          # current model speed (always >= 0)
    estop: bool = False
    held: Optional[tuple] = None     # (element_id, port, direction) blocking head
    functions: dict[int, bool] = field(default_factory=dict)
    locked_by: Optional[str] = None  # operator username holding control
    created_at: float = field(default_factory=time.time)

    # -- physics glue ----------------------------------------------------
    def total_length_mm(self, locos: dict[str, LocoProfile]) -> float:
        return sum(locos[i].length_mm for i in self.loco_ids if i in locos) + self.stock_length_mm

    def lead_loco(self, locos: dict[str, LocoProfile]) -> LocoProfile | None:
        return locos.get(self.loco_ids[0]) if self.loco_ids else None

    def head_position(self) -> tuple[Traversal, float] | None:
        """Return (traversal, offset_from_entry) of the movement-leading end."""
        if not self.traversals:
            return None
        if self.direction >= 0:
            tr = self.traversals[-1]
            return tr, self.odometer_mm - tr.start_arc
        tr = self.traversals[0]
        return tr, self.odometer_mm - tr.start_arc

    def occupied_arcs(self, locos: dict[str, LocoProfile]) -> tuple[float, float]:
        length = self.total_length_mm(locos)
        if self.direction >= 0:
            return self.odometer_mm - length, self.odometer_mm
        return self.odometer_mm, self.odometer_mm + length

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id, "name": self.name, "loco_ids": self.loco_ids,
            "stock_length_mm": self.stock_length_mm, "load_factor": self.load_factor,
            "odometer_mm": self.odometer_mm,
            "traversals": [t.to_dict() for t in self.traversals],
            "direction": self.direction, "pending_direction": self.pending_direction,
            "throttle_step": self.throttle_step,
            "speed_mm_s": self.speed_mm_s, "estop": self.estop,
            "functions": {str(k): v for k, v in self.functions.items()},
            "locked_by": self.locked_by, "created_at": self.created_at,
        }

    @staticmethod
    def from_dict(d: dict[str, Any]) -> "Train":
        d = dict(d)
        d["traversals"] = [Traversal.from_dict(t) for t in d.get("traversals", [])]
        d["functions"] = {int(k): v for k, v in d.get("functions", {}).items()}
        return Train(**d)
