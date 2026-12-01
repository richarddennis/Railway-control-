"""Real-time railway simulation engine.

Runs independently of any connected client.  Drives train physics and
movement, block occupancy, interlocking updates and event generation at a
fixed tick rate.  Supports a deterministic mode (manual stepping) for
reproducible tests.
"""
from __future__ import annotations

import asyncio
import time
import uuid
from collections import deque
from typing import Any, Callable, Optional

from .events import EventLog
from .graph import TrackGraph, NextMove
from .interlocking import Interlocking, RouteDecision
from .models import (
    Layout, LocoProfile, Train, Traversal, TrackSegment, Turnout,
    SignalAspect,
)
from .physics import physics_step, scale_speed_mph, step_to_target_speed
from ..hardware.base import CommandStation


class SimulationEngine:
    def __init__(self, layout: Layout, command_station: CommandStation,
                 events: EventLog, tick_hz: float = 20.0,
                 broadcast_hz: float = 10.0):
        self.layout = layout
        self.graph = TrackGraph(layout)
        self.cs = command_station
        self.events = events
        self.tick_hz = tick_hz
        self.broadcast_hz = broadcast_hz
        self.interlocking = Interlocking(layout, self.graph, self._il_event)

        self.locos: dict[str, LocoProfile] = {}
        self.trains: dict[str, Train] = {}

        self.global_estop = False
        self.track_power = True
        self.autorun = True                 # False -> deterministic stepping
        self.sim_time = 0.0
        self.tick_count = 0

        # metrics
        self._tick_durations: deque[float] = deque(maxlen=2000)
        self._task: Optional[asyncio.Task] = None
        self._state_subs: list[Callable[[dict[str, Any]], None]] = []
        self._dirty = True                  # state changed -> snapshot/broadcast
        self._broadcast_counter = 0
        self.cs.connect()

    # ==================================================================
    # Lifecycle
    # ==================================================================
    async def start(self) -> None:
        self.cs.connect()
        if self.autorun and self._task is None:
            self._task = asyncio.create_task(self._run_loop())
        self.events.emit("info", "system", "Simulation engine started",
                         {"tick_hz": self.tick_hz, "autorun": self.autorun})

    async def stop(self) -> None:
        if self._task:
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass
            self._task = None
        self.cs.disconnect()

    async def _run_loop(self) -> None:
        interval = 1.0 / self.tick_hz
        next_t = time.perf_counter()
        while True:
            started = time.perf_counter()
            self.step(interval)
            elapsed = time.perf_counter() - started
            self._tick_durations.append(elapsed)
            # broadcast at reduced rate
            self._broadcast_counter += 1
            if self._broadcast_counter >= max(1, round(self.tick_hz / self.broadcast_hz)):
                self._broadcast_counter = 0
                self._publish_state()
            next_t += interval
            delay = next_t - time.perf_counter()
            if delay < -interval:           # badly behind: resynchronise
                next_t = time.perf_counter()
                delay = interval
            await asyncio.sleep(max(0.0, delay))

    # ==================================================================
    # Events
    # ==================================================================
    def _il_event(self, level: str, message: str, context: dict) -> None:
        self.events.emit(level, "interlocking", message, context)

    def subscribe_state(self, fn: Callable[[dict[str, Any]], None]) -> None:
        self._state_subs.append(fn)

    def _publish_state(self) -> None:
        state = self.live_state()
        for fn in list(self._state_subs):
            try:
                fn(state)
            except Exception:
                pass

    # ==================================================================
    # Layout management
    # ==================================================================
    def replace_layout(self, layout: Layout) -> None:
        """Hot-swap the layout (editor save).  Trains on removed elements are
        stopped and reported."""
        self.layout = layout
        self.graph = TrackGraph(layout)
        self.interlocking = Interlocking(layout, self.graph, self._il_event)
        orphans = []
        for tid, train in list(self.trains.items()):
            if any(self.layout.element(tr.element_id) is None for tr in train.traversals):
                orphans.append(train.name)
                train.throttle_step = 0
                train.speed_mm_s = 0.0
                del self.trains[tid]
        if orphans:
            self.events.emit("warning", "simulation",
                             f"Trains removed by layout edit: {', '.join(orphans)}", {})
        self._dirty = True

    # ==================================================================
    # Locomotive + train management
    # ==================================================================
    def add_loco(self, profile: LocoProfile) -> None:
        self.locos[profile.id] = profile
        self._dirty = True

    def remove_loco(self, loco_id: str) -> bool:
        if loco_id not in self.locos:
            return False
        for t in list(self.trains.values()):
            if loco_id in t.loco_ids:
                return False            # in use
        del self.locos[loco_id]
        self._dirty = True
        return True

    def spawn_train(self, name: str, loco_ids: list[str], element_id: str,
                    offset_mm: float = 0.0, stock_length_mm: float = 0.0,
                    load_factor: float = 0.0) -> Train:
        el = self.layout.element(element_id)
        if not isinstance(el, TrackSegment):
            raise ValueError("trains can only be placed on track segments")
        for lid in loco_ids:
            if lid not in self.locos:
                raise ValueError(f"unknown locomotive {lid}")
        occ = self.compute_occupancy()
        if el.block_id and occ.get(el.block_id):
            raise ValueError(f"block {el.block_id} is occupied")

        offset_mm = max(0.0, min(offset_mm, el.length_mm))
        tr = Traversal(element_id=element_id, entry_port="a", exit_port="b",
                       start_arc=-offset_mm, trav_len=el.length_mm)
        train = Train(id=uuid.uuid4().hex[:10], name=name, loco_ids=list(loco_ids),
                      stock_length_mm=stock_length_mm, load_factor=load_factor,
                      odometer_mm=0.0, traversals=[tr])
        # extend traversals backward so the train's full length is represented
        length = train.total_length_mm(self.locos)
        guard = 0
        while (train.odometer_mm - train.traversals[0].start_arc) < length and guard < 100:
            guard += 1
            first = train.traversals[0]
            mv = self.graph.resolve_next(first.element_id, first.entry_port)
            if mv.kind != "element":
                break                       # tail hangs over a buffer stop
            train.traversals.insert(0, Traversal(
                element_id=mv.element_id, entry_port=mv.entry_port,
                exit_port=mv.exit_port,
                start_arc=first.start_arc - mv.trav_len, trav_len=mv.trav_len))
        # reject placement that would overlap another train in any block
        occ = self.compute_occupancy()
        lo, hi = train.occupied_arcs(self.locos)
        for t in train.traversals:
            if t.start_arc + t.trav_len < lo or t.start_arc > hi:
                continue
            el2 = self.layout.element(t.element_id)
            if el2 and el2.block_id and occ.get(el2.block_id):
                raise ValueError(f"block {el2.block_id} is occupied")
        self.trains[train.id] = train
        self.events.emit("info", "simulation",
                         f"Train '{name}' placed on {el.name or element_id}",
                         {"train_id": train.id})
        self._dirty = True
        return train

    def remove_train(self, train_id: str) -> bool:
        train = self.trains.pop(train_id, None)
        if train is None:
            return False
        self.events.emit("info", "simulation", f"Train '{train.name}' removed",
                         {"train_id": train_id})
        self._dirty = True
        return True

    # ==================================================================
    # Control commands (called from API layer)
    # ==================================================================
    def set_throttle(self, train_id: str, step: int, direction: Optional[int] = None,
                     source: str = "api") -> None:
        train = self._train_or_raise(train_id)
        loco = train.lead_loco(self.locos)
        if loco is None:
            raise ValueError("train has no locomotive")
        step = max(0, min(int(step), loco.speed_steps - 1))
        if direction is not None:
            direction = 1 if direction >= 0 else -1
            if direction != train.direction and train.speed_mm_s > 0.5:
                # realistic behaviour: direction applies once stopped
                train.pending_direction = direction
            else:
                train.direction = direction
                train.pending_direction = None
        train.throttle_step = step
        train.estop = False
        ack = self.cs.set_throttle(loco.dcc_address, step, train.direction)
        if not ack.ok:
            self.events.emit("warning", "hardware",
                             f"Throttle command not acknowledged: {ack.detail}",
                             {"train_id": train_id})
        self._dirty = True

    def set_function(self, train_id: str, function: int, on: bool) -> None:
        train = self._train_or_raise(train_id)
        loco = train.lead_loco(self.locos)
        if loco is None:
            raise ValueError("train has no locomotive")
        if function < 0 or function >= loco.num_functions:
            raise ValueError(f"function F{function} out of range (F0-F{loco.num_functions - 1})")
        train.functions[function] = on
        self.cs.set_function(loco.dcc_address, function, on)
        self._dirty = True

    def emergency_stop_train(self, train_id: str) -> None:
        train = self._train_or_raise(train_id)
        train.estop = True
        train.throttle_step = 0
        loco = train.lead_loco(self.locos)
        if loco:
            self.cs.set_throttle(loco.dcc_address, 0, train.direction)
        self.events.emit("critical", "simulation",
                         f"Emergency stop: train '{train.name}'", {"train_id": train_id})
        self._dirty = True

    def emergency_stop_all(self, source: str = "api") -> None:
        self.global_estop = True
        for t in self.trains.values():
            t.estop = True
            t.throttle_step = 0
        self.cs.emergency_stop()
        self.events.emit("critical", "simulation",
                         f"GLOBAL EMERGENCY STOP ({source})", {})
        self._dirty = True

    def reset_emergency_stop(self) -> None:
        self.global_estop = False
        for t in self.trains.values():
            t.estop = False
        self.events.emit("warning", "simulation", "Emergency stop reset", {})
        self._dirty = True

    def throw_point(self, point_id: str, position: str) -> RouteDecision:
        occ = self.compute_occupancy()
        decision = self.interlocking.can_move_point(point_id, occ)
        if not decision.ok:
            self.events.emit("warning", "interlocking",
                             f"Point move rejected: {decision.reason}",
                             {"point_id": point_id})
            return decision
        pt = self.layout.turnouts[point_id]
        thrown = position == "reverse"
        ack = self.cs.set_turnout(pt.accessory_address, thrown)
        if not ack.ok:
            self.interlocking.fail_point(point_id, True)
            return RouteDecision(False, f"hardware fault: {ack.detail}")
        pt.position = position
        self.events.emit("info", "interlocking",
                         f"Point {pt.name or point_id} -> {position}",
                         {"point_id": point_id, "position": position})
        self._dirty = True
        return RouteDecision(True)

    def set_route(self, route_id: str, train_id: Optional[str] = None) -> RouteDecision:
        occ = self.compute_occupancy()
        return self.interlocking.set_route(route_id, occ, train_id)

    def release_route(self, route_id: str) -> bool:
        return self.interlocking.release_route(route_id)

    # ==================================================================
    # Occupancy
    # ==================================================================
    def compute_occupancy(self) -> dict[str, set[str]]:
        occ: dict[str, set[str]] = {}
        for train in self.trains.values():
            lo, hi = train.occupied_arcs(self.locos)
            for tr in train.traversals:
                if tr.start_arc + tr.trav_len < lo or tr.start_arc > hi:
                    continue
                el = self.layout.element(tr.element_id)
                if el is not None and el.block_id:
                    occ.setdefault(el.block_id, set()).add(train.id)
        return occ

    def train_block(self, train_id: str) -> Optional[str]:
        train = self.trains.get(train_id)
        if not train:
            return None
        hp = train.head_position()
        if not hp:
            return None
        el = self.layout.element(hp[0].element_id)
        return getattr(el, "block_id", None) if el else None

    # ==================================================================
    # Movement
    # ==================================================================
    def _gradient_for(self, train: Train) -> float:
        hp = train.head_position()
        if not hp:
            return 0.0
        tr, _ = hp
        el = self.layout.element(tr.element_id)
        if not isinstance(el, TrackSegment):
            return 0.0
        moving_forward = train.direction >= 0
        # entered via 'a' moving to 'b': gradient as defined; else inverted
        entered_at_a = tr.entry_port == "a"
        sign = 1.0 if (entered_at_a == moving_forward) else -1.0
        return el.gradient * sign

    def _advance(self, train: Train, dist: float) -> None:
        if not train.traversals:
            return
        train.odometer_mm += train.direction * dist
        guard = 0
        while guard < 100:
            guard += 1
            if train.direction >= 0:
                tr = train.traversals[-1]
                overshoot = train.odometer_mm - (tr.start_arc + tr.trav_len)
                if overshoot <= 0:
                    break
                mv = self._crossing_checks(train, tr, tr.exit_port)
                if mv is None:
                    train.odometer_mm = tr.start_arc + tr.trav_len
                    train.speed_mm_s = 0.0
                    train.held = (tr.element_id, tr.exit_port, 1)
                    break
                train.traversals.append(Traversal(
                    element_id=mv.element_id, entry_port=mv.entry_port,
                    exit_port=mv.exit_port,
                    start_arc=tr.start_arc + tr.trav_len, trav_len=mv.trav_len))
            else:
                tr = train.traversals[0]
                undershoot = tr.start_arc - train.odometer_mm
                if undershoot <= 0:
                    break
                mv = self._crossing_checks(train, tr, tr.entry_port)
                if mv is None:
                    train.odometer_mm = tr.start_arc
                    train.speed_mm_s = 0.0
                    train.held = (tr.element_id, tr.entry_port, -1)
                    break
                train.traversals.insert(0, Traversal(
                    element_id=mv.element_id, entry_port=mv.entry_port,
                    exit_port=mv.exit_port,
                    start_arc=tr.start_arc - mv.trav_len, trav_len=mv.trav_len))
        # bound history: drop traversals far outside the train's extent
        if len(train.traversals) > 400:
            lo, hi = train.occupied_arcs(self.locos)
            train.traversals = [t for t in train.traversals
                                if t.start_arc + t.trav_len >= lo - 50 and t.start_arc <= hi + 50] \
                               or train.traversals[-50:]

    def _crossing_checks(self, train: Train, tr: Traversal, port: str) -> Optional[NextMove]:
        """Validate a boundary crossing; returns NextMove or None if stopped."""
        # SPAD detection (forward moves past a red signal facing us)
        for sig_id in self.graph.boundary_signals(tr.element_id, port):
            sig = self.layout.signals.get(sig_id)
            if sig and sig.aspect == SignalAspect.RED.value and train.speed_mm_s > 0:
                self.events.emit("critical", "simulation",
                                 f"SPAD: train '{train.name}' passed signal "
                                 f"{sig.name or sig_id} at danger",
                                 {"train_id": train.id, "signal_id": sig_id})
        mv = self.graph.resolve_next(tr.element_id, port)
        if mv.kind != "element":
            if train.held is None:          # emit once, not every tick
                reason = {"buffer": "buffer stop reached",
                          "blocked_point": mv.reason,
                          "failed_point": mv.reason}.get(mv.kind, mv.reason)
                self.events.emit("warning", "simulation",
                                 f"Train '{train.name}' stopped: {reason}",
                                 {"train_id": train.id})
            return None
        # occupied-block protection: never move into a block with another train
        nel = self.layout.element(mv.element_id)
        block = getattr(nel, "block_id", None)
        if block:
            occ = self.compute_occupancy()
            others = occ.get(block, set()) - {train.id}
            if others:
                if train.held is None:
                    self.events.emit("warning", "simulation",
                                     f"Train '{train.name}' held at occupied block {block}",
                                     {"train_id": train.id, "block_id": block})
                return None
        return mv

    def _try_unhold(self, train: Train) -> None:
        """Re-check a held train's blocking condition without emitting events."""
        held = train.held
        if held is None:
            return
        el_id, port, held_dir = held
        if train.direction != held_dir or train.throttle_step == 0:
            train.held = None
            return
        mv = self.graph.resolve_next(el_id, port)
        if mv.kind != "element":
            return
        nel = self.layout.element(mv.element_id)
        block = getattr(nel, "block_id", None)
        if block:
            occ = self.compute_occupancy()
            if occ.get(block, set()) - {train.id}:
                return
        train.held = None
        self.events.emit("info", "simulation",
                         f"Train '{train.name}' released — line ahead clear",
                         {"train_id": train.id})

    # ==================================================================
    # Main step
    # ==================================================================
    def step(self, dt: float) -> None:
        self.sim_time += dt
        self.tick_count += 1

        for train in list(self.trains.values()):
            loco = train.lead_loco(self.locos)
            if loco is None:
                continue
            if self.global_estop or not self.track_power:
                train.estop = self.global_estop or train.estop
            # apply pending direction reversal once stopped
            if train.pending_direction is not None and train.speed_mm_s < 0.05:
                train.direction = train.pending_direction
                train.pending_direction = None
            if train.held is not None:
                # held at a buffer / occupied block / failed point: no creep,
                # re-check the blocking condition each tick
                train.speed_mm_s = 0.0
                self._try_unhold(train)
                continue
            dist = physics_step(loco, train, dt, self._gradient_for(train))
            if dist > 0 and train.speed_mm_s > 0:
                self._advance(train, dist)

        occupancy = self.compute_occupancy()
        self.interlocking.update_route_progress(occupancy)
        aspects = self.interlocking.update_signals(occupancy)
        for sid, aspect in aspects.items():
            sig = self.layout.signals.get(sid)
            if sig and sig.aspect != aspect:
                sig.aspect = aspect
                self._dirty = True

    def step_many(self, ticks: int, dt: float) -> None:
        """Deterministic stepping for tests and the stress harness."""
        for _ in range(ticks):
            self.step(dt)

    # ==================================================================
    # State serialisation
    # ==================================================================
    def live_state(self) -> dict[str, Any]:
        occupancy = self.compute_occupancy()
        occupancy_all = {b: sorted(occupancy.get(b, set()))
                         for b in self.layout.block_ids()}
        trains = []
        for t in self.trains.values():
            loco = t.lead_loco(self.locos)
            xy = self.train_xy(t)
            trains.append({
                "id": t.id, "name": t.name,
                "loco_ids": t.loco_ids,
                "direction": t.direction,
                "throttle_step": t.throttle_step,
                "speed_mm_s": round(t.speed_mm_s, 2),
                "scale_mph": round(scale_speed_mph(t), 1),
                "estop": t.estop,
                "functions": {str(k): v for k, v in t.functions.items() if k >= 0 and v},
                "block": self.train_block(t.id),
                "x": xy[0] if xy else None,
                "y": xy[1] if xy else None,
                "locked_by": t.locked_by,
                "loco_name": loco.name if loco else None,
            })
        return {
            "sim_time": round(self.sim_time, 2),
            "tick": self.tick_count,
            "global_estop": self.global_estop,
            "track_power": self.track_power,
            "trains": trains,
            "occupancy": {b: sorted(ts) for b, ts in occupancy.items()},
            "occupancy_all": occupancy_all,
            "turnouts": {t.id: {"position": t.position, "failed": t.failed,
                                "locked_by": t.locked_by}
                         for t in self.layout.turnouts.values()},
            "signals": {s.id: s.aspect for s in self.layout.signals.values()},
            "routes": {r.id: {"active": r.active, "name": r.name,
                              "entry_signal_id": r.entry_signal_id}
                       for r in self.layout.routes.values()},
        }

    def train_xy(self, train: Train) -> Optional[tuple[float, float]]:
        """Interpolate the train's head position for the track diagram."""
        hp = train.head_position()
        if not hp:
            return None
        tr, offset = hp
        el = self.layout.element(tr.element_id)
        if el is None:
            return None
        if isinstance(el, TrackSegment):
            pts = el.polyline()
            target = offset if tr.entry_port == "a" else el.length_mm - offset
            return self._point_along(pts, target)
        # turnout: interpolate heel<->branch
        if isinstance(el, Turnout):
            if tr.entry_port == "heel":
                bx, by = (el.nx, el.ny) if tr.exit_port == "normal" else (el.rx, el.ry)
                total = el.branch_length(tr.exit_port)
                f = max(0.0, min(1.0, offset / total))
                return (el.hx + (bx - el.hx) * f, el.hy + (by - el.hy) * f)
            else:
                sx, sy = (el.nx, el.ny) if tr.entry_port == "normal" else (el.rx, el.ry)
                total = el.branch_length(tr.entry_port)
                f = max(0.0, min(1.0, offset / total))
                return (sx + (el.hx - sx) * f, sy + (el.hy - sy) * f)
        return None

    @staticmethod
    def _point_along(pts: list[list[float]], dist: float) -> tuple[float, float]:
        remaining = dist
        for i in range(1, len(pts)):
            x0, y0 = pts[i - 1]
            x1, y1 = pts[i]
            seg = ((x1 - x0) ** 2 + (y1 - y0) ** 2) ** 0.5
            if remaining <= seg and seg > 0:
                f = remaining / seg
                return (x0 + (x1 - x0) * f, y0 + (y1 - y0) * f)
            remaining -= seg
        return (pts[-1][0], pts[-1][1])

    def snapshot(self) -> dict[str, Any]:
        return {
            "layout_name": self.layout.name,
            "sim_time": self.sim_time,
            "locos": [l.to_dict() for l in self.locos.values()],
            "trains": [t.to_dict() for t in self.trains.values()],
            "turnout_positions": {t.id: t.position for t in self.layout.turnouts.values()},
            "active_routes": [r.id for r in self.layout.routes.values() if r.active],
            "global_estop": self.global_estop,
        }

    def restore(self, snap: dict[str, Any]) -> None:
        """Restore operating state after a restart.  Tolerates layout edits."""
        if snap.get("layout_name") != self.layout.name:
            self.events.emit("warning", "system",
                             "Snapshot layout mismatch; starting fresh", {})
            return
        self.locos = {l["id"]: LocoProfile.from_dict(l) for l in snap.get("locos", [])}
        for tid, pos in snap.get("turnout_positions", {}).items():
            pt = self.layout.turnouts.get(tid)
            if pt:
                pt.position = pos
        restored = 0
        for td in snap.get("trains", []):
            try:
                train = Train.from_dict(td)
                if any(self.layout.element(tr.element_id) is None for tr in train.traversals):
                    continue
                train.speed_mm_s = 0.0        # safe restart: everything stopped
                train.throttle_step = 0
                self.trains[train.id] = train
                restored += 1
            except Exception:
                continue
        for rid in snap.get("active_routes", []):
            route = self.layout.routes.get(rid)
            if route:
                route.active = True
                for b in route.blocks:
                    self.interlocking.block_reservation[b] = rid
                for pid in route.points:
                    pt = self.layout.turnouts.get(pid)
                    if pt:
                        pt.locked_by = rid
        self.sim_time = snap.get("sim_time", 0.0)
        self._dirty = True
        self.events.emit("info", "system",
                         f"State restored ({restored} trains)", {})

    # ==================================================================
    # Metrics + health
    # ==================================================================
    def metrics(self) -> dict[str, Any]:
        d = list(self._tick_durations)
        avg = sum(d) / len(d) if d else 0.0
        return {
            "tick_hz": self.tick_hz,
            "ticks": self.tick_count,
            "sim_time_s": round(self.sim_time, 1),
            "tick_duration_ms": {
                "avg": round(avg * 1000, 3),
                "max": round(max(d) * 1000, 3) if d else 0.0,
                "samples": len(d),
            },
            "trains": len(self.trains),
            "locos": len(self.locos),
            "autorun": self.autorun,
        }

    def health(self) -> dict[str, Any]:
        return {
            "status": "ok",
            "command_station": self.cs.status(),
            "simulation": self.metrics(),
            "global_estop": self.global_estop,
        }

    # ==================================================================
    def _train_or_raise(self, train_id: str) -> Train:
        train = self.trains.get(train_id)
        if train is None:
            raise KeyError(f"unknown train {train_id}")
        return train
