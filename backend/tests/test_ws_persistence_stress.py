"""WebSocket channel, persistence/recovery, MQTT conventions, stress."""
import json
import time

from tests.conftest import login


# ---------------------------------------------------------------------------
# WebSocket

def test_ws_requires_auth(client):
    import pytest
    from starlette.websockets import WebSocketDisconnect
    with pytest.raises(WebSocketDisconnect):
        with client.websocket_connect("/ws"):
            pass


def test_ws_snapshot_and_control(client, admin_headers):
    token = admin_headers["Authorization"].split()[1]
    with client.websocket_connect(f"/ws?token={token}") as ws:
        msg = json.loads(ws.receive_text())
        assert msg["type"] == "snapshot"
        assert "layout" in msg and "state" in msg and "locos" in msg
        assert len(msg["layout"]["segments"]) > 10
        tid = msg["state"]["trains"][0]["id"]
        ws.send_text(json.dumps({"action": "throttle", "train_id": tid, "step": 60}))
        ack = json.loads(ws.receive_text())
        # may receive state broadcast before ack; skip until ack
        while ack.get("type") != "ack":
            ack = json.loads(ws.receive_text())
        assert ack["ok"] is True
        ws.send_text(json.dumps({"action": "point", "point_id": "P4",
                                 "position": "reverse"}))
        ack = json.loads(ws.receive_text())
        while ack.get("type") != "ack":
            ack = json.loads(ws.receive_text())
        assert ack["ok"] is True
        # state broadcast should arrive (autorun on in app fixture)
        seen_state = False
        for _ in range(50):
            m = json.loads(ws.receive_text())
            if m.get("type") == "state" and m["state"]["turnouts"]["P4"]["position"] == "reverse":
                seen_state = True
                break
        assert seen_state


def test_ws_reconnect_restores_state(client, admin_headers):
    token = admin_headers["Authorization"].split()[1]
    with client.websocket_connect(f"/ws?token={token}") as ws:
        snap1 = json.loads(ws.receive_text())
    with client.websocket_connect(f"/ws?token={token}") as ws:
        snap2 = json.loads(ws.receive_text())
    assert snap2["state"]["tick"] >= snap1["state"]["tick"]


# ---------------------------------------------------------------------------
# Persistence & recovery

def test_state_recovery_after_restart(settings):
    from app.main import create_app
    from starlette.testclient import TestClient

    with TestClient(create_app(settings)) as c1:
        h = login(c1)
        c1.post("/api/points/P3", headers=h, json={"position": "reverse"})
        tid = c1.get("/api/trains", headers=h).json()[0]["id"]
        c1.post(f"/api/trains/{tid}/throttle", headers=h, json={"step": 70})
        state_before = c1.get("/api/state", headers=h).json()

    # second app instance over the same data dir = restart
    with TestClient(create_app(settings)) as c2:
        h = login(c2)
        state = c2.get("/api/state", headers=h).json()
        assert state["turnouts"]["P3"]["position"] == "reverse"
        assert len(state["trains"]) == len(state_before["trains"])
        # safe restart: everything at stand
        assert all(t["speed_mm_s"] == 0 for t in state["trains"])


# ---------------------------------------------------------------------------
# MQTT conventions (unit level; broker integration tested with mosquitto)

def test_mqtt_command_handling(engine, settings):
    from app.mqtt_integration.client import MqttIntegration
    from app.core.events import EventLog
    mqtt = MqttIntegration(settings, engine, engine.events)
    train = next(iter(engine.trains.values()))
    mqtt._handle_command("rcc/cmd/estop", "ON")
    assert engine.global_estop is True
    mqtt._handle_command("rcc/cmd/estop", "OFF")
    assert engine.global_estop is False
    mqtt._handle_command("rcc/cmd/point/P3", "reverse")
    assert engine.layout.turnouts["P3"].position == "reverse"
    mqtt._handle_command(f"rcc/cmd/train/{train.id}/throttle",
                         json.dumps({"step": 50, "direction": 1}))
    assert train.throttle_step == 50
    mqtt._handle_command(f"rcc/cmd/train/{train.id}/estop", "ON")
    assert train.estop is True


# ---------------------------------------------------------------------------
# Stress

def test_stress_many_trains(engine):
    import random
    rng = random.Random(7)
    segs = list(engine.layout.segments.values())
    locos = list(engine.locos.keys())
    created = 0
    for i in range(12):
        for _ in range(30):
            seg = rng.choice(segs)
            try:
                engine.spawn_train(f"Stress-{i}", [rng.choice(locos)], seg.id,
                                   offset_mm=rng.uniform(0, seg.length_mm / 2))
                created += 1
                break
            except ValueError:
                continue
    for t in engine.trains.values():
        engine.set_throttle(t.id, rng.randint(30, 110), rng.choice([1, -1]))
    n_ticks = 2000
    t0 = time.perf_counter()
    engine.step_many(n_ticks, 0.05)
    elapsed = time.perf_counter() - t0
    rate = n_ticks / elapsed
    assert rate > 500, f"simulation too slow: {rate:.0f} ticks/s"
    # everything still consistent
    occ = engine.compute_occupancy()
    assert isinstance(occ, dict)
    assert engine.sim_time > 0
