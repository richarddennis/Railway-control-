"""Railway signalling and interlocking engine.

Responsibilities:
  * route reservation and conflict detection
  * point positioning validation, locking and failure handling
  * signal aspect calculation from the *actual* railway state
  * sequential (track-circuit) route release behind passing trains
  * prevention of movement authority into occupied or unavailable blocks

The engine is pure: it receives occupancy from the simulation and returns
decisions + events; it never touches the network or hardware directly.
"""
from __future__ import annotations

import itertools
from dataclasses import dataclass, field
from typing import Callable, Optional

from .graph import TrackGraph
from .models import (
    Layout, Route, SignalAspect, ASPECT_ORDER, PointPosition,
)


@dataclass
class RouteDecision:
    ok: bool
    reason: str = ""


@dataclass
class RouteRuntime:
    last_occupied_index: Optional[int] = None   # progress of the train
    released_count: int = 0


class Interlocking:
    def __init__(self, layout: Layout, graph: TrackGraph,
                 event_sink: Callable[[str, str, dict], None]):
        self.layout = layout
        self.graph = graph
        self.event_sink = event_sink          # (level, message, context)
        self.route_runtime: dict[str, RouteRuntime] = {}
        self.block_reservation: dict[str, str] = {}   # block_id -> route_id
        self._conflicts: dict[str, set[str]] = {}
        self._recompute_conflicts()

    # ------------------------------------------------------------------
    def _recompute_conflicts(self) -> None:
        self._conflicts = {rid: set() for rid in self.layout.routes}
        for a, b in itertools.combinations(self.layout.routes.values(), 2):
            if set(a.blocks) & set(b.blocks):
                self._conflicts[a.id].add(b.id)
                self._conflicts[b.id].add(a.id)
                continue
            for pid, pos in a.points.items():
                if pid in b.points and b.points[pid] != pos:
                    self._conflicts[a.id].add(b.id)
                    self._conflicts[b.id].add(a.id)
                    break

    def reload_layout(self) -> None:
        self.route_runtime.clear()
        self.block_reservation.clear()
        self._recompute_conflicts()

    def conflicts(self, route_id: str) -> list[str]:
        return sorted(self._conflicts.get(route_id, set()))

    # ------------------------------------------------------------------
    # Route setting
    # ------------------------------------------------------------------
    def set_route(self, route_id: str, occupancy: dict[str, set[str]],
                  train_id: Optional[str] = None) -> RouteDecision:
        route = self.layout.routes.get(route_id)
        if route is None:
            return RouteDecision(False, f"unknown route {route_id}")
        if route.active:
            return RouteDecision(False, f"route {route.name or route_id} already set")

        for other_id in self._conflicts.get(route_id, set()):
            other = self.layout.routes[other_id]
            if other.active:
                return RouteDecision(
                    False, f"conflicts with active route {other.name or other_id}")

        for block in route.blocks:
            occupants = occupancy.get(block, set())
            if train_id:
                occupants = occupants - {train_id}
            if occupants:
                return RouteDecision(False, f"block {block} occupied")
            if block in self.block_reservation:
                return RouteDecision(
                    False, f"block {block} reserved by {self.block_reservation[block]}")

        for pid, required in route.points.items():
            pt = self.layout.turnouts.get(pid)
            if pt is None:
                return RouteDecision(False, f"route refers to unknown point {pid}")
            if pt.failed:
                return RouteDecision(False, f"point {pt.name or pid} failed")
            if pt.locked_by and pt.locked_by != route_id:
                return RouteDecision(False, f"point {pt.name or pid} locked by {pt.locked_by}")

        # All checks passed: reserve blocks, move + lock points.
        for block in route.blocks:
            self.block_reservation[block] = route_id
        for pid, required in route.points.items():
            pt = self.layout.turnouts[pid]
            pt.position = required
            pt.locked_by = route_id
        route.active = True
        route.locked_train_id = train_id
        self.route_runtime[route_id] = RouteRuntime()
        self.event_sink("info", f"Route set: {route.name or route_id}",
                        {"route_id": route_id})
        return RouteDecision(True)

    def release_route(self, route_id: str, reason: str = "manual release") -> bool:
        route = self.layout.routes.get(route_id)
        if route is None or not route.active:
            return False
        for block in route.blocks:
            self.block_reservation.pop(block, None)
        for pid in route.points:
            pt = self.layout.turnouts.get(pid)
            if pt and pt.locked_by == route_id:
                pt.locked_by = None
        route.active = False
        route.locked_train_id = None
        self.route_runtime.pop(route_id, None)
        self.event_sink("info", f"Route released: {route.name or route_id} ({reason})",
                        {"route_id": route_id})
        return True

    # ------------------------------------------------------------------
    # Sequential route release driven by train movement
    # ------------------------------------------------------------------
    def update_route_progress(self, occupancy: dict[str, set[str]]) -> None:
        for route_id, route in list(self.layout.routes.items()):
            if not route.active:
                continue
            rt = self.route_runtime.setdefault(route_id, RouteRuntime())
            occ_index: Optional[int] = None
            for i, block in enumerate(route.blocks):
                if occupancy.get(block):
                    occ_index = i
                    break
            if occ_index is not None:
                rt.last_occupied_index = occ_index
                # release trailing blocks the train has cleared
                for j in range(rt.released_count, occ_index):
                    self.block_reservation.pop(route.blocks[j], None)
                rt.released_count = max(rt.released_count, occ_index)
            elif rt.last_occupied_index is not None:
                # train has completely left the route's blocks
                self.release_route(route_id, "train cleared route")

    # ------------------------------------------------------------------
    # Point control
    # ------------------------------------------------------------------
    def can_move_point(self, point_id: str, occupancy: dict[str, set[str]]) -> RouteDecision:
        pt = self.layout.turnouts.get(point_id)
        if pt is None:
            return RouteDecision(False, f"unknown point {point_id}")
        if pt.failed:
            return RouteDecision(False, f"point {pt.name or point_id} failed")
        if pt.locked_by:
            return RouteDecision(False, f"point {pt.name or point_id} locked by route {pt.locked_by}")
        if pt.block_id and occupancy.get(pt.block_id):
            return RouteDecision(False, f"point {pt.name or point_id} block occupied")
        return RouteDecision(True)

    def fail_point(self, point_id: str, failed: bool = True) -> None:
        pt = self.layout.turnouts.get(point_id)
        if pt is None:
            return
        pt.failed = failed
        if failed:
            self.event_sink("critical", f"Point failure: {pt.name or point_id}",
                            {"point_id": point_id})
        else:
            self.event_sink("info", f"Point repaired: {pt.name or point_id}",
                            {"point_id": point_id})

    # ------------------------------------------------------------------
    # Signal aspects from live state
    # ------------------------------------------------------------------
    def update_signals(self, occupancy: dict[str, set[str]]) -> dict[str, str]:
        """Recompute every signal aspect and write it to the layout.
        Returns {signal_id: aspect}."""
        aspects: dict[str, str] = {}
        for sig in self.layout.signals.values():
            aspect = self._aspect_for(sig.id, occupancy).value
            sig.aspect = aspect
            aspects[sig.id] = aspect
        return aspects

    def _aspect_for(self, signal_id: str, occupancy: dict[str, set[str]]) -> SignalAspect:
        sig = self.layout.signals[signal_id]

        # Absolute block: a signal only clears with an established route.
        route = next((r for r in self.layout.routes.values()
                      if r.active and r.entry_signal_id == signal_id), None)
        if route is None:
            return SignalAspect.RED

        # Route integrity: points still correctly set?
        for pid, required in route.points.items():
            pt = self.layout.turnouts.get(pid)
            if pt is None or pt.failed or pt.position != required:
                return SignalAspect.RED

        # First route block must be clear for the signal to clear.
        first_block = route.blocks[0] if route.blocks else None
        if first_block and occupancy.get(first_block):
            return SignalAspect.RED

        # 4-aspect lookahead: scan the live track ahead of the boundary,
        # collapsing consecutive hops that lie within the same block.
        ahead = self.graph.scan_ahead(sig.element_id, sig.port, max_blocks=6)
        block_states: list[bool] = []   # True = occupied
        last_block = object()
        for hop in ahead:
            bid = hop["block_id"]
            if bid is None or bid == last_block:
                continue
            last_block = bid
            block_states.append(bool(occupancy.get(bid)))
            if len(block_states) >= 3:
                break

        if not ahead:
            return SignalAspect.RED             # facing danger (failed point etc.)
        if block_states and block_states[0]:
            return SignalAspect.RED
        if len(block_states) > 1 and block_states[1]:
            return SignalAspect.YELLOW
        if len(block_states) > 2 and block_states[2]:
            return SignalAspect.DOUBLE_YELLOW
        # truncated scan (buffer / short section) caps at yellow
        if len(block_states) < 2:
            return SignalAspect.YELLOW
        if len(block_states) < 3:
            return SignalAspect.DOUBLE_YELLOW
        return SignalAspect.GREEN
