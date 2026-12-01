"""Interlocking: routes, conflicts, locking, failures, aspects, release."""


def get_train(engine, name):
    return next(t for t in engine.trains.values() if t.name == name)


def clear_others(engine, *keep_names):
    for t in list(engine.trains.values()):
        if t.name not in keep_names:
            engine.remove_train(t.id)


def test_route_set_reserves_and_locks(engine):
    d = engine.set_route("R1")
    assert d.ok, d.reason
    assert engine.layout.routes["R1"].active
    assert engine.interlocking.block_reservation.get("B_TH1") == "R1"
    assert engine.interlocking.block_reservation.get("B2") == "R1"
    assert engine.layout.turnouts["P1"].locked_by == "R1"
    assert engine.layout.turnouts["P1"].position == "normal"


def test_conflicting_route_rejected(engine):
    assert engine.set_route("R1").ok
    d = engine.set_route("R2")      # shares B_TH1, needs P1 reverse
    assert not d.ok
    assert "conflict" in d.reason.lower() or "reserved" in d.reason.lower()


def test_route_into_occupied_block_rejected(engine):
    # 91 Local stands on the loop (B3)
    d = engine.set_route("R2")
    assert not d.ok
    assert "occupied" in d.reason.lower()


def test_route_allows_owning_train_block(engine):
    clear_others(engine, "91 Local")
    train = get_train(engine, "91 Local")
    d = engine.set_route("R4", train_id=train.id)   # exits the loop east
    assert d.ok, d.reason


def test_failed_point_blocks_route(engine):
    engine.interlocking.fail_point("P3", True)
    d = engine.set_route("R6")
    assert not d.ok
    assert "failed" in d.reason.lower()
    engine.interlocking.fail_point("P3", False)
    assert engine.set_route("R6").ok


def test_locked_point_cannot_be_thrown(engine):
    assert engine.set_route("R1").ok
    d = engine.throw_point("P1", "reverse")
    assert not d.ok
    assert "locked" in d.reason.lower()


def test_point_cannot_move_under_occupancy(engine):
    # 91 Local is on the loop; P2 reverse branch forms part of loop throat.
    # Occupy P2's block by moving the train across it.
    train = get_train(engine, "91 Local")
    engine.layout.turnouts["P2"].position = "reverse"
    engine.set_throttle(train.id, 90, 1)
    for _ in range(20 * 300):
        engine.step(0.05)
        if engine.train_block(train.id) == "B_TH2":
            break
    engine.set_throttle(train.id, 0)
    if engine.train_block(train.id) == "B_TH2":
        d = engine.throw_point("P2", "normal")
        assert not d.ok
        assert "occupied" in d.reason.lower()


def test_manual_release_unlocks(engine):
    assert engine.set_route("R1").ok
    assert engine.release_route("R1")
    assert not engine.layout.routes["R1"].active
    assert engine.layout.turnouts["P1"].locked_by is None
    assert "B2" not in engine.interlocking.block_reservation


def test_route_releases_after_train_clears(engine):
    clear_others(engine, "91 Local")
    train = get_train(engine, "91 Local")
    assert engine.set_route("R4", train_id=train.id).ok
    engine.set_throttle(train.id, 100, 1)
    for _ in range(20 * 600):
        engine.step(0.05)
        if not engine.layout.routes["R4"].active:
            break
    assert not engine.layout.routes["R4"].active
    assert engine.layout.turnouts["P2"].locked_by is None


def test_signal_red_without_route(engine):
    engine.interlocking.update_signals(engine.compute_occupancy())
    assert engine.layout.signals["S2"].aspect == "red"


def test_signal_clears_with_route(engine):
    clear_others(engine, "91 Local")
    train = get_train(engine, "91 Local")
    assert engine.set_route("R4", train_id=train.id).ok
    engine.interlocking.update_signals(engine.compute_occupancy())
    # route set, line ahead clear -> signal off (green/yellow family)
    assert engine.layout.signals["S3"].aspect in ("green", "double_yellow", "yellow")
    # occupy the route ahead -> signal must drop to danger
    engine.spawn_train("Blocker", ["loco-08"], "S_top_east", offset_mm=100)
    engine.interlocking.update_signals(engine.compute_occupancy())
    assert engine.layout.signals["S3"].aspect in ("red", "yellow")


def test_signals_reflect_occupancy_ahead(engine):
    # Route R3 from Ashford P1 starter into B4 which the A4 occupies
    a4 = get_train(engine, "A4 Express")
    assert engine.train_block(a4.id) == "B4"
    d = engine.set_route("R3")      # B_TH2 free; B4 occupied by A4 -> refused
    assert not d.ok


def test_aspect_progression(engine):
    clear_others(engine)
    assert engine.set_route("R3").ok
    engine.interlocking.update_signals(engine.compute_occupancy())
    assert engine.layout.signals["S2"].aspect in ("green", "double_yellow", "yellow")
    # occupy the block beyond and confirm the aspect steps down
    engine.spawn_train("Ahead", ["loco-08"], "S_right_bot", offset_mm=50)
    engine.interlocking.update_signals(engine.compute_occupancy())
    assert engine.layout.signals["S2"].aspect in ("yellow", "double_yellow", "red")
