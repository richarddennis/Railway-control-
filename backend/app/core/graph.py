"""Track graph connectivity and movement resolution.

The layout is a graph whose nodes are element *ports* joined by shared
coordinates.  Movement resolution decides which element a train enters when
it leaves another, honouring turnout positions, failed points and buffer
stops.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

from .models import (
    Layout, TrackSegment, Turnout, PointPosition, coord_key,
)


@dataclass
class NextMove:
    """Result of resolving movement across a boundary."""
    kind: str                     # "element" | "buffer" | "blocked_point" | "failed_point"
    element_id: str = ""
    entry_port: str = ""
    exit_port: str = ""
    trav_len: float = 0.0
    reason: str = ""


class TrackGraph:
    """Connectivity index over a layout.  Rebuilt when the layout changes."""

    def __init__(self, layout: Layout):
        self.layout = layout
        # coord key -> list of (element_id, port)
        self.junctions: dict[tuple[int, int], list[tuple[str, str]]] = {}
        self.rebuild()

    def rebuild(self) -> None:
        self.junctions.clear()
        for seg in self.layout.segments.values():
            for port, (x, y) in seg.ports().items():
                self.junctions.setdefault(coord_key(x, y), []).append((seg.id, port))
        for t in self.layout.turnouts.values():
            for port, (x, y) in t.ports().items():
                self.junctions.setdefault(coord_key(x, y), []).append((t.id, port))

    # -- helpers ---------------------------------------------------------
    def port_coord(self, element_id: str, port: str) -> tuple[float, float]:
        el = self.layout.element(element_id)
        assert el is not None
        return el.ports()[port]

    def neighbours(self, element_id: str, port: str) -> list[tuple[str, str]]:
        x, y = self.port_coord(element_id, port)
        return [ep for ep in self.junctions.get(coord_key(x, y), [])
                if ep != (element_id, port)]

    def boundary_signals(self, element_id: str, port: str) -> list[str]:
        """Signal ids standing at this boundary facing traffic leaving element."""
        return [s.id for s in self.layout.signals.values()
                if s.element_id == element_id and s.port == port]

    # -- movement resolution ----------------------------------------------
    def resolve_next(self, element_id: str, exit_port: str) -> NextMove:
        """Where does a train go when leaving `element_id` via `exit_port`?"""
        layout = self.layout
        nbrs = self.neighbours(element_id, exit_port)
        if not nbrs:
            return NextMove(kind="buffer", reason="buffer stop / end of track")

        # Prefer turnouts over plain continuation when both exist (a valid
        # layout should never have >2 ports at one coordinate).
        nbrs.sort(key=lambda ep: 0 if ep[0] in layout.turnouts else 1)
        nid, nport = nbrs[0]
        el = layout.element(nid)
        if el is None:
            return NextMove(kind="buffer", reason="dangling connection")

        if isinstance(el, TrackSegment):
            exit_p = "b" if nport == "a" else "a"
            return NextMove(kind="element", element_id=nid, entry_port=nport,
                            exit_port=exit_p, trav_len=el.length_mm)

        # Turnout
        assert isinstance(el, Turnout)
        if nport == "heel":
            if el.failed:
                return NextMove(kind="failed_point", element_id=nid,
                                reason=f"point {el.name or nid} failed")
            branch = el.position  # facing move: follow set branch
            return NextMove(kind="element", element_id=nid, entry_port="heel",
                            exit_port=branch, trav_len=el.branch_length(branch))
        # trailing move through a branch
        if el.failed:
            return NextMove(kind="failed_point", element_id=nid,
                            reason=f"point {el.name or nid} failed")
        if el.position != nport:
            return NextMove(
                kind="blocked_point", element_id=nid,
                reason=f"point {el.name or nid} set against trailing move")
        return NextMove(kind="element", element_id=nid, entry_port=nport,
                        exit_port="heel", trav_len=el.branch_length(nport))

    # -- ahead scanning (for signal aspects) --------------------------------
    def scan_ahead(self, element_id: str, exit_port: str, max_blocks: int = 3
                   ) -> list[dict]:
        """Walk ahead from a boundary and report the blocks encountered.

        Returns up to ``max_blocks`` entries: {"block_id", "signals": [...]}
        in order of distance ahead.  Stops at failed / wrongly-set facing
        points (danger) or buffer stops.
        """
        out: list[dict] = []
        current = element_id
        port = exit_port
        seen: set[str] = set()
        for _ in range(64):  # hard loop guard
            el = self.layout.element(current)
            if el is None or current in seen:
                break
            seen.add(current)
            mv = self.resolve_next(current, port)
            if mv.kind != "element":
                break
            nel = self.layout.element(mv.element_id)
            if nel is None:
                break
            sigs = self.boundary_signals(current, port)
            block = getattr(nel, "block_id", None)
            out.append({"block_id": block, "signals": sigs,
                        "element_id": mv.element_id})
            if len([o for o in out if o["block_id"]]) >= max_blocks:
                break
            current, port = mv.element_id, mv.exit_port
        return out
