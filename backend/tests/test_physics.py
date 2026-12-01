"""Locomotive physics and scale-speed tests."""
import math

from app.core.models import LocoProfile, mm_s_to_scale_mph, scale_mph_to_mm_s
from app.core.physics import (
    effective_accel, physics_step, step_to_target_speed, stopping_distance_mm,
)


def test_scale_speed_round_trip():
    for mph in (0, 1.5, 20, 75, 125):
        assert abs(mm_s_to_scale_mph(scale_mph_to_mm_s(mph)) - mph) < 1e-9


def test_scale_speed_oo_value():
    # 76 mph real == 1 mph model; 1 mph = 447.04 mm/s real -> /76 model
    assert abs(scale_mph_to_mm_s(76.0) - 447.04) < 1e-6


def test_speed_steps_monotonic_and_zero():
    p = LocoProfile(id="t", max_scale_mph=75, speed_steps=128)
    assert step_to_target_speed(p, 0) == 0.0
    prev = 0.0
    for step in range(2, 128):
        v = step_to_target_speed(p, step)
        assert v > prev
        prev = v
    assert abs(prev - p.max_speed_mm_s()) < 1e-6


def clear_others(engine, keep_name):
    for t in list(engine.trains.values()):
        if t.name != keep_name:
            engine.remove_train(t.id)


def test_no_instantaneous_speed_change(engine):
    train = next(t for t in engine.trains.values() if t.name == "A4 Express")
    engine.set_throttle(train.id, 126, 1)
    engine.step(0.05)
    loco = train.lead_loco(engine.locos)
    assert 0 < train.speed_mm_s < loco.max_speed_mm_s() * 0.2


def test_accelerates_to_target(engine):
    clear_others(engine, "A4 Express")
    train = next(t for t in engine.trains.values() if t.name == "A4 Express")
    loco = train.lead_loco(engine.locos)
    engine.set_throttle(train.id, 127, 1)
    engine.step_many(20 * 300, 0.05)          # up to 5 sim-minutes, laps the loop
    assert train.speed_mm_s == loco.max_speed_mm_s()


def test_service_braking_curve(engine):
    clear_others(engine, "91 Local")
    train = next(t for t in engine.trains.values() if t.name == "91 Local")
    engine.layout.turnouts["P2"].position = "reverse"   # let it leave the loop
    engine.layout.turnouts["P1"].position = "reverse"
    engine.set_throttle(train.id, 126, 1)
    engine.step_many(20 * 300, 0.05)
    top = train.speed_mm_s
    assert top > 0
    engine.set_throttle(train.id, 0)
    speeds = []
    for _ in range(20 * 300):
        engine.step(0.05)
        speeds.append(train.speed_mm_s)
        if train.speed_mm_s == 0:
            break
    assert speeds[-1] == 0.0
    assert all(b <= a + 1e-9 for a, b in zip(speeds, speeds[1:]))   # monotonic down
    assert speeds[0] < top                                          # decelerating


def test_emergency_brake_faster_than_service(engine):
    clear_others(engine, "91 Local")
    engine.layout.turnouts["P2"].position = "reverse"
    engine.layout.turnouts["P1"].position = "reverse"

    def stop_ticks(estop):
        t = next(x for x in engine.trains.values() if x.name == "91 Local")
        engine.set_throttle(t.id, 126, 1)
        engine.step_many(20 * 300, 0.05)
        engine.set_throttle(t.id, 0)
        if estop:
            engine.emergency_stop_train(t.id)
        n = 0
        while t.speed_mm_s > 0 and n < 20 * 300:
            engine.step(0.05)
            n += 1
        t.estop = False
        return n

    service = stop_ticks(estop=False)
    emergency = stop_ticks(estop=True)
    assert emergency < service


def test_load_slows_acceleration(engine):
    light = next(t for t in engine.trains.values() if t.name == "91 Local")
    heavy = next(t for t in engine.trains.values() if t.name == "47 Goods")
    assert heavy.load_factor > light.load_factor
    la = effective_accel(light.lead_loco(engine.locos), light)
    ha = effective_accel(heavy.lead_loco(engine.locos), heavy)
    assert ha < la


def test_gradient_assists_and_resists(engine):
    train = next(t for t in engine.trains.values() if t.name == "A4 Express")
    loco = train.lead_loco(engine.locos)
    engine.set_throttle(train.id, 60, 1)
    engine.step_many(20 * 10, 0.05)
    v_flat = train.speed_mm_s
    # reset and climb: gradient effect reduces acceleration rate
    train.speed_mm_s = 0.0
    from app.core.physics import gradient_accel
    assert gradient_accel(10.0) < 0       # uphill opposes motion
    assert gradient_accel(-10.0) > 0      # downhill assists


def test_stopping_distance_positive():
    p = LocoProfile(id="t", accel_rate=5, brake_rate=10, estop_rate=40)
    from app.core.models import Train
    t = Train(id="x", name="x", loco_ids=["t"], speed_mm_s=100.0)
    d_service = stopping_distance_mm(p, t)
    d_estop = stopping_distance_mm(p, t, emergency=True)
    assert d_service > d_estop > 0
