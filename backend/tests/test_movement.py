"""Train movement, turnout traversal, buffer stops and block occupancy."""


def get_train(engine, name):
    return next(t for t in engine.trains.values() if t.name == name)


def clear_others(engine, *keep_names):
    for t in list(engine.trains.values()):
        if t.name not in keep_names:
            engine.remove_train(t.id)


def drive_until(engine, train, predicate, max_ticks=20 * 600):
    for _ in range(max_ticks):
        engine.step(0.05)
        if predicate():
            return True
    return False


def test_train_moves_forward_across_segments(engine):
    train = get_train(engine, "A4 Express")
    start = engine.train_xy(train)
    engine.set_throttle(train.id, 126, 1)
    assert drive_until(engine, train,
                       lambda: engine.train_block(train.id) not in ("B4",))
    end = engine.train_xy(train)
    assert start != end
    assert engine.train_block(train.id) in ("B_TH3", "B5", "B8")


def test_buffer_stop_halts_train(engine):
    train = engine.spawn_train("Shunt", ["loco-08"], "S_siding1", offset_mm=10)
    engine.set_throttle(train.id, 100, 1)
    ok = drive_until(engine, train, lambda: train.speed_mm_s == 0.0
                     and train.odometer_mm > 100)
    assert ok
    # stopped at the far end, not past it
    tr = train.traversals[-1]
    assert tr.element_id == "S_siding1"
    assert train.odometer_mm <= tr.start_arc + tr.trav_len + 1e-6


def test_facing_point_follows_normal_branch(engine):
    clear_others(engine)          # keep the loop clear of demo trains
    train = engine.spawn_train("Local", ["loco-91"], "S_top_west", offset_mm=0)
    engine.layout.turnouts["P1"].position = "normal"
    engine.set_throttle(train.id, 80, 1)
    assert drive_until(engine, train,
                       lambda: engine.train_block(train.id) == "B2")
    assert any(t.element_id == "S_ash_main" for t in train.traversals)


def test_facing_point_follows_reverse_branch(engine):
    clear_others(engine)
    train = engine.spawn_train("Local", ["loco-91"], "S_top_west", offset_mm=0)
    engine.layout.turnouts["P1"].position = "reverse"
    engine.set_throttle(train.id, 80, 1)
    assert drive_until(engine, train,
                       lambda: engine.train_block(train.id) == "B3")
    assert any(t.element_id == "S_ash_loop" for t in train.traversals)


def test_trailing_move_against_set_point_stops_train(engine):
    # train in the Ashford loop heads west; P1 set to normal (against it)
    train = get_train(engine, "91 Local")
    engine.layout.turnouts["P1"].position = "normal"
    engine.set_throttle(train.id, 80, -1)     # reverse direction: heading west
    assert drive_until(engine, train, lambda: train.speed_mm_s == 0.0
                       and engine.sim_time > 5)
    # must NOT have passed through the point
    assert not any(t.element_id == "S_top_west" for t in train.traversals)


def test_failed_point_stops_facing_train(engine):
    train = engine.spawn_train("Local", ["loco-91"], "S_top_west", offset_mm=0)
    engine.interlocking.fail_point("P1", True)
    engine.set_throttle(train.id, 80, 1)
    assert drive_until(engine, train, lambda: train.speed_mm_s == 0.0
                       and engine.sim_time > 3)
    assert not any(t.element_id == "S_ash_main" for t in train.traversals)


def test_long_train_occupies_multiple_blocks(engine):
    clear_others(engine)
    train = engine.spawn_train("LongGoods", ["loco-47"], "S_ash_main",
                               offset_mm=800, stock_length_mm=2500,
                               load_factor=0.9)
    occ = engine.compute_occupancy()
    blocks = {b for b, ts in occ.items() if train.id in ts}
    assert "B2" in blocks
    assert "B_TH1" in blocks or "B1" in blocks   # trailing west of the platform
    assert len(blocks) >= 2


def test_occupied_block_protection(engine):
    # the 47 Goods stands on Millbrook platform (B6); drive another train at it
    clear_others(engine, "47 Goods")
    runner = engine.spawn_train("Runner", ["loco-91"], "S_bot_east", offset_mm=0)
    engine.layout.turnouts["P5"].position = "normal"
    engine.set_throttle(runner.id, 126, 1)
    drive_until(engine, runner, lambda: runner.speed_mm_s == 0.0
                and engine.sim_time > 10)
    # runner must never enter B6 while the goods train is there
    for tr in runner.traversals:
        assert tr.element_id != "S_bot_mid"


def test_reverse_movement_retraces_path(engine):
    clear_others(engine)
    train = engine.spawn_train("Shuttle", ["loco-91"], "S_top_east", offset_mm=100)
    engine.set_throttle(train.id, 60, 1)
    drive_until(engine, train, lambda: engine.train_block(train.id) == "B_TH3")
    engine.set_throttle(train.id, 0)
    drive_until(engine, train, lambda: train.speed_mm_s == 0)
    engine.set_throttle(train.id, 60, -1)
    assert drive_until(engine, train, lambda: engine.train_block(train.id) == "B4")
