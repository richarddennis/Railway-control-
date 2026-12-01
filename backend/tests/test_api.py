"""REST API: auth, RBAC, control endpoints, layout persistence."""
from tests.conftest import login


def test_health_open(client):
    r = client.get("/healthz")
    assert r.status_code == 200
    r = client.get("/api/health")
    assert r.status_code == 200
    assert r.json()["command_station"]["connected"] is True


def test_login_required(client):
    assert client.get("/api/state").status_code == 401


def test_login_bad_password(client):
    r = client.post("/api/auth/login", json={"username": "admin", "password": "wrong"})
    assert r.status_code == 401


def test_rbac_viewer_cannot_control(client, admin_headers):
    client.post("/api/users", headers=admin_headers,
                json={"username": "vicky", "password": "viewer1", "role": "viewer"})
    vh = login(client, "vicky", "viewer1")
    assert client.get("/api/state", headers=vh).status_code == 200
    trains = client.get("/api/trains", headers=vh).json()
    r = client.post(f"/api/trains/{trains[0]['id']}/throttle", headers=vh,
                    json={"step": 50})
    assert r.status_code == 403


def test_throttle_and_estop_flow(client, admin_headers):
    trains = client.get("/api/trains", headers=admin_headers).json()
    tid = trains[0]["id"]
    r = client.post(f"/api/trains/{tid}/throttle", headers=admin_headers,
                    json={"step": 80, "direction": 1})
    assert r.status_code == 200
    r = client.post(f"/api/trains/{tid}/estop", headers=admin_headers)
    assert r.status_code == 200
    state = client.get("/api/state", headers=admin_headers).json()
    t = next(x for x in state["trains"] if x["id"] == tid)
    assert t["estop"] is True
    r = client.post("/api/estop/reset", headers=admin_headers)
    assert r.status_code == 200


def test_global_estop(client, admin_headers):
    r = client.post("/api/estop", headers=admin_headers)
    assert r.status_code == 200
    state = client.get("/api/state", headers=admin_headers).json()
    assert state["global_estop"] is True
    assert all(t["estop"] for t in state["trains"])


def test_unknown_train_404(client, admin_headers):
    r = client.post("/api/trains/nope/throttle", headers=admin_headers,
                    json={"step": 10})
    assert r.status_code == 404


def test_route_set_and_conflict_via_api(client, admin_headers):
    r = client.post("/api/routes/set", headers=admin_headers, json={"route_id": "R1"})
    assert r.status_code == 200
    r = client.post("/api/routes/set", headers=admin_headers, json={"route_id": "R2"})
    assert r.status_code == 409
    r = client.post("/api/routes/R1/release", headers=admin_headers)
    assert r.status_code == 200
    r = client.post("/api/routes/set", headers=admin_headers, json={"route_id": "R2"})
    assert r.status_code == 409      # B3 occupied by 91 Local


def test_point_throw_and_lock_via_api(client, admin_headers):
    r = client.post("/api/points/P3", headers=admin_headers, json={"position": "reverse"})
    assert r.status_code == 200
    state = client.get("/api/state", headers=admin_headers).json()
    assert state["turnouts"]["P3"]["position"] == "reverse"
    r = client.post("/api/routes/set", headers=admin_headers, json={"route_id": "R6"})
    assert r.status_code == 200
    r = client.post("/api/points/P3", headers=admin_headers, json={"position": "normal"})
    assert r.status_code == 409      # locked by route


def test_layout_round_trip(client, admin_headers):
    layout = client.get("/api/layout", headers=admin_headers).json()
    assert len(layout["segments"]) > 10
    layout["name"] = "Test Layout Copy"
    r = client.put("/api/layout", headers=admin_headers, json=layout)
    assert r.status_code == 200
    names = client.get("/api/layouts", headers=admin_headers).json()["layouts"]
    assert "Test Layout Copy" in names
    r = client.post("/api/layout/load/Test Layout Copy", headers=admin_headers)
    assert r.status_code == 200


def test_operator_locking(client, admin_headers):
    client.post("/api/users", headers=admin_headers,
                json={"username": "olivia", "password": "secret1", "role": "operator"})
    oh = login(client, "olivia", "secret1")
    tid = client.get("/api/trains", headers=oh).json()[0]["id"]
    assert client.post(f"/api/trains/{tid}/acquire", headers=oh).status_code == 200
    # second operator cannot control the locked train
    client.post("/api/users", headers=admin_headers,
                json={"username": "oscar", "password": "secret2", "role": "operator"})
    o2 = login(client, "oscar", "secret2")
    r = client.post(f"/api/trains/{tid}/throttle", headers=o2, json={"step": 30})
    assert r.status_code == 423
    # admin force-release
    r = client.post(f"/api/trains/{tid}/release", headers=admin_headers)
    assert r.status_code == 200
    r = client.post(f"/api/trains/{tid}/throttle", headers=o2, json={"step": 30})
    assert r.status_code == 200


def test_loco_profile_edit_saved(client, admin_headers):
    locos = client.get("/api/locos", headers=admin_headers).json()
    loco = next(l for l in locos if l["id"] == "loco-47")
    loco["max_scale_mph"] = 70.0
    loco.pop("id")
    r = client.put("/api/locos/loco-47", headers=admin_headers, json=loco)
    assert r.status_code == 200
    locos = client.get("/api/locos", headers=admin_headers).json()
    assert next(l for l in locos if l["id"] == "loco-47")["max_scale_mph"] == 70.0


def test_user_management(client, admin_headers):
    r = client.post("/api/users", headers=admin_headers,
                    json={"username": "op1", "password": "pass123", "role": "operator"})
    assert r.status_code == 200
    users = client.get("/api/users", headers=admin_headers).json()
    assert any(u["username"] == "op1" for u in users)
    assert login(client, "op1", "pass123")
    r = client.delete("/api/users/op1", headers=admin_headers)
    assert r.status_code == 200
