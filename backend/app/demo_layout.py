"""Demonstration railway: 'Ashford & Millbrook'.

A substantial OO layout (~4.6 m x 2.3 m) featuring:
  * continuous main running line (rounded rectangle)
  * Ashford station with two platforms and a passing loop
  * Millbrook station on the south main
  * a junction to a quarry branch with two sidings
  * a goods siding off Millbrook
  * 5 power points, 10 signals, 18 detection blocks, 14 interlocked routes
  * 4 locomotives with distinct physics profiles
"""
from __future__ import annotations

import math

from .core.models import (
    Layout, TrackSegment, Turnout, Signal, Route, LocoProfile, LocoType,
)


def _arc(x0: float, y0: float, x1: float, y1: float,
         cx: float, cy: float) -> list[list[float]]:
    """Interior points of a circular arc from (x0,y0) to (x1,y1) about (cx,cy)."""
    a0 = math.atan2(y0 - cy, x0 - cx)
    a1 = math.atan2(y1 - cy, x1 - cx)
    # choose the shorter direction
    while a1 - a0 > math.pi:
        a1 -= 2 * math.pi
    while a0 - a1 > math.pi:
        a1 += 2 * math.pi
    r = math.hypot(x0 - cx, y0 - cy)
    pts = []
    for i in range(1, 8):
        a = a0 + (a1 - a0) * i / 8
        pts.append([cx + r * math.cos(a), cy + r * math.sin(a)])
    return pts


def build_demo_layout() -> Layout:
    lay = Layout(name="Ashford & Millbrook")
    S = lay.segments

    def seg(id, name, a, b, block, kind="track", platform="", gradient=0.0, via=None):
        S[id] = TrackSegment(id=id, name=name, ax=a[0], ay=a[1], bx=b[0], by=b[1],
                             via=via or [], block_id=block, kind=kind,
                             platform=platform, gradient=gradient)

    # --- main running line (clockwise from Ashford west throat) -----------
    seg("S_top_west", "West Approach", (900, 300), (1000, 300), "B1")
    seg("S_ash_main", "Ashford Platform 1", (1250, 300), (2850, 300), "B2",
        kind="station", platform="Ashford 1")
    seg("S_ash_loop", "Ashford Platform 2", (1150, 450), (2900, 450), "B3",
        kind="station", platform="Ashford 2")
    seg("S_top_east", "East Approach", (3100, 300), (3600, 300), "B4", gradient=3.0)
    seg("C_ne", "North-East Curve", (3600, 300), (4000, 700), "B4",
        via=_arc(3600, 300, 4000, 700, 3600, 700))
    seg("S_right_top", "East Side North", (4000, 700), (4000, 900), "B4", gradient=4.0)
    seg("S_right_bot", "East Side South", (4000, 1300), (4000, 1500), "B5", gradient=-4.0)
    seg("C_se", "South-East Curve", (4000, 1500), (3600, 1900), "B5",
        via=_arc(4000, 1500, 3600, 1900, 3600, 1500))
    seg("S_bot_east", "Millbrook East Approach", (3600, 1900), (2900, 1900), "B5")
    seg("S_bot_mid", "Millbrook Platform", (1500, 1900), (2700, 1900), "B6",
        kind="station", platform="Millbrook")
    seg("S_bot_west", "Millbrook West", (900, 1900), (1500, 1900), "B_MW")
    seg("C_sw", "South-West Curve", (900, 1900), (500, 1500), "B7",
        via=_arc(900, 1900, 500, 1500, 900, 1500))
    seg("S_left", "West Side", (500, 700), (500, 1500), "B7")
    seg("C_nw", "North-West Curve", (500, 700), (900, 300), "B7",
        via=_arc(500, 700, 900, 300, 900, 700))

    # --- quarry branch ------------------------------------------------------
    seg("S_branch1", "Branch Line", (4200, 1100), (4700, 1100), "B8", gradient=6.0)
    seg("S_siding1", "Quarry Siding 1", (4900, 1100), (5300, 1100), "B9", kind="siding")
    seg("S_siding2", "Quarry Siding 2", (4850, 1250), (5300, 1250), "B10", kind="siding")
    seg("S_goods", "Goods Siding", (2800, 2050), (3400, 2050), "B11", kind="siding")

    # --- points -------------------------------------------------------------
    T = lay.turnouts
    T["P1"] = Turnout(id="P1", name="Ashford West", hx=1000, hy=300,
                      nx=1250, ny=300, rx=1150, ry=450,
                      length_normal_mm=250, length_reverse_mm=212,
                      block_id="B_TH1", accessory_address=101)
    T["P2"] = Turnout(id="P2", name="Ashford East", hx=3100, hy=300,
                      nx=2850, ny=300, rx=2900, ry=450,
                      length_normal_mm=250, length_reverse_mm=212,
                      block_id="B_TH2", accessory_address=102)
    T["P3"] = Turnout(id="P3", name="Quarry Junction", hx=4000, hy=1300,
                      nx=4000, ny=900, rx=4200, ry=1100,
                      length_normal_mm=400, length_reverse_mm=283,
                      block_id="B_TH3", accessory_address=103)
    T["P4"] = Turnout(id="P4", name="Siding Ladder", hx=4700, hy=1100,
                      nx=4900, ny=1100, rx=4850, ry=1250,
                      length_normal_mm=200, length_reverse_mm=212,
                      block_id="B_TH4", accessory_address=104)
    T["P5"] = Turnout(id="P5", name="Goods Junction", hx=2900, hy=1900,
                      nx=2700, ny=1900, rx=2800, ry=2050,
                      length_normal_mm=200, length_reverse_mm=212,
                      block_id="B_TH5", accessory_address=105)

    # --- signals -------------------------------------------------------------
    G = lay.signals

    def sig(id, name, element, port):
        x, y = S[element].ports()[port] if element in S else T[element].ports()[port]
        G[id] = Signal(id=id, name=name, element_id=element, port=port, x=x, y=y)

    sig("S1", "West Approach Home", "S_top_west", "b")
    sig("S2", "Ashford P1 Starter", "S_ash_main", "b")
    sig("S3", "Ashford P2 Starter", "S_ash_loop", "b")
    sig("S4", "East Junction Home", "S_right_top", "b")
    sig("S5", "Branch Return Home", "S_branch1", "a")
    sig("S6", "Millbrook Home", "S_bot_east", "b")
    sig("S7", "Millbrook Starter", "S_bot_mid", "a")
    sig("S8", "Siding Ladder Home", "S_branch1", "b")
    sig("S9", "Ashford Loop West", "S_ash_loop", "a")
    sig("S10", "Ashford P1 West", "S_ash_main", "a")

    # --- routes ----------------------------------------------------------------
    R = lay.routes

    def route(id, name, entry, blocks, points):
        R[id] = Route(id=id, name=name, entry_signal_id=entry,
                      blocks=blocks, points=points)

    route("R1", "West Approach to Ashford P1", "S1", ["B_TH1", "B2"], {"P1": "normal"})
    route("R2", "West Approach to Ashford P2", "S1", ["B_TH1", "B3"], {"P1": "reverse"})
    route("R3", "Ashford P1 to East", "S2", ["B_TH2", "B4"], {"P2": "normal"})
    route("R4", "Ashford P2 to East", "S3", ["B_TH2", "B4"], {"P2": "reverse"})
    route("R5", "East Junction to South Curve", "S4", ["B_TH3", "B5"], {"P3": "normal"})
    route("R6", "East Junction to Branch", "S4", ["B_TH3", "B8"], {"P3": "reverse"})
    route("R7", "Branch to South Curve", "S5", ["B_TH3", "B5"], {"P3": "reverse"})
    route("R8", "Millbrook Arrive", "S6", ["B_TH5", "B6"], {"P5": "normal"})
    route("R9", "Goods Siding Arrive", "S6", ["B_TH5", "B11"], {"P5": "reverse"})
    route("R10", "Millbrook to West", "S7", ["B_MW", "B7", "B1"], {})
    route("R11", "Ladder to Siding 1", "S8", ["B_TH4", "B9"], {"P4": "normal"})
    route("R12", "Ladder to Siding 2", "S8", ["B_TH4", "B10"], {"P4": "reverse"})
    route("R13", "Ashford Loop to West", "S9", ["B_TH1", "B1"], {"P1": "reverse"})
    route("R14", "Ashford P1 to West", "S10", ["B_TH1", "B1"], {"P1": "normal"})

    # --- camera associations (streams configured by the operator) -------------
    lay.cameras = [
        {"id": "cam-ashford", "name": "Ashford Station", "url": "",
         "location": {"x": 2000, "y": 380}, "note": "RTSP/HLS URL configured in UI"},
        {"id": "cam-quarry", "name": "Quarry Sidings", "url": "",
         "location": {"x": 4900, "y": 1180}, "note": "RTSP/HLS URL configured in UI"},
    ]
    return lay


def demo_locos() -> list[LocoProfile]:
    return [
        LocoProfile(id="loco-a4", name="LNER A4 'Mallard'", dcc_address=4,
                    loco_type=LocoType.STEAM.value, max_scale_mph=90,
                    accel_rate=5.0, brake_rate=8.0, estop_rate=36.0,
                    mass_t=100, length_mm=260, momentum=1.2),
        LocoProfile(id="loco-47", name="Class 47 Diesel", dcc_address=47,
                    loco_type=LocoType.DIESEL.value, max_scale_mph=75,
                    accel_rate=6.5, brake_rate=10.0, estop_rate=40.0,
                    mass_t=112, length_mm=240, momentum=1.0),
        LocoProfile(id="loco-91", name="Class 91 Electric", dcc_address=91,
                    loco_type=LocoType.ELECTRIC.value, max_scale_mph=110,
                    accel_rate=8.0, brake_rate=12.0, estop_rate=45.0,
                    mass_t=84, length_mm=250, momentum=0.9),
        LocoProfile(id="loco-08", name="Class 08 Shunter", dcc_address=8,
                    loco_type=LocoType.DIESEL.value, max_scale_mph=20,
                    accel_rate=4.0, brake_rate=14.0, estop_rate=50.0,
                    mass_t=50, length_mm=120, momentum=0.8),
    ]


def populate_demo_trains(engine) -> None:
    """Place the demo service trains (all at stand)."""
    for loco in demo_locos():
        engine.add_loco(loco)
    engine.spawn_train("A4 Express", ["loco-a4"], "S_right_top", offset_mm=100,
                       stock_length_mm=600, load_factor=0.5)
    engine.spawn_train("47 Goods", ["loco-47"], "S_bot_mid", offset_mm=900,
                       stock_length_mm=1200, load_factor=0.9)
    engine.spawn_train("91 Local", ["loco-91"], "S_ash_loop", offset_mm=700,
                       stock_length_mm=700, load_factor=0.4)
