"""REST API surface."""
from __future__ import annotations

from typing import Any, Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from ..api.deps import AppState, current_principal, get_state, require
from ..auth.security import Principal, ROLE_RANK
from ..core.models import Layout, LocoProfile

router = APIRouter(prefix="/api")


# ---------------------------------------------------------------------------
# Schemas

class LoginRequest(BaseModel):
    username: str
    password: str


class UserRequest(BaseModel):
    username: str = Field(min_length=2, max_length=40)
    password: str = Field(min_length=6, max_length=128)
    role: str = "viewer"


class ThrottleRequest(BaseModel):
    step: int = Field(ge=0, le=127)
    direction: Optional[int] = None   # +1 / -1


class FunctionRequest(BaseModel):
    function: int = Field(ge=0, le=28)
    on: bool


class PointRequest(BaseModel):
    position: str = Field(pattern="^(normal|reverse)$")


class RouteRequest(BaseModel):
    route_id: str
    train_id: Optional[str] = None


class SpawnTrainRequest(BaseModel):
    name: str = Field(min_length=1, max_length=60)
    loco_ids: list[str]
    element_id: str
    offset_mm: float = 0.0
    stock_length_mm: float = 0.0
    load_factor: float = Field(default=0.0, ge=0.0, le=1.0)


class LocoUpsert(BaseModel):
    name: str
    dcc_address: int = Field(ge=1, le=10239)
    loco_type: str = "diesel"
    max_scale_mph: float = Field(gt=0, le=200)
    accel_rate: float = Field(gt=0, le=100)
    brake_rate: float = Field(gt=0, le=200)
    estop_rate: float = Field(gt=0, le=400)
    mass_t: float = Field(default=80, gt=0)
    speed_steps: int = Field(default=128)
    num_functions: int = Field(default=29, ge=1, le=69)
    length_mm: float = Field(default=220, gt=0)
    momentum: float = Field(default=1.0, gt=0, le=5)


class StepRequest(BaseModel):
    ticks: int = Field(default=20, ge=1, le=100000)
    dt: float = Field(default=0.05, gt=0, le=1.0)


class CameraUpsert(BaseModel):
    id: str
    name: str
    url: str = ""
    location: dict[str, float] = Field(default_factory=dict)


# ---------------------------------------------------------------------------
# Auth

@router.post("/auth/login")
async def login(req: LoginRequest, state: AppState = Depends(get_state)):
    p = state.auth.authenticate(req.username, req.password)
    if p is None:
        state.events.emit("warning", "auth", f"Failed login: {req.username}", {})
        raise HTTPException(401, "invalid credentials")
    state.events.emit("info", "auth", f"Login: {p.username} ({p.role})", {})
    return {"token": state.auth.token_for(p), "username": p.username,
            "role": p.role, "session_id": p.session_id}


@router.get("/auth/me")
async def me(p: Principal = Depends(current_principal)):
    return {"username": p.username, "role": p.role}


@router.get("/users")
async def list_users(state: AppState = Depends(get_state),
                     p: Principal = Depends(require("admin"))):
    return state.db.list_users()


@router.post("/users")
async def create_user(req: UserRequest, state: AppState = Depends(get_state),
                      p: Principal = Depends(require("admin"))):
    try:
        state.auth.create_user(req.username, req.password, req.role)
    except ValueError as e:
        raise HTTPException(400, str(e))
    state.events.emit("info", "auth", f"User created: {req.username} ({req.role})", {})
    return {"ok": True}


@router.delete("/users/{username}")
async def delete_user(username: str, state: AppState = Depends(get_state),
                      p: Principal = Depends(require("admin"))):
    if username == p.username:
        raise HTTPException(400, "cannot delete yourself")
    if not state.db.delete_user(username):
        raise HTTPException(404, "user not found")
    return {"ok": True}


# ---------------------------------------------------------------------------
# Layout

@router.get("/layout")
async def get_layout(state: AppState = Depends(get_state),
                     p: Principal = Depends(current_principal)):
    return state.engine.layout.to_dict()


@router.put("/layout")
async def save_layout(layout: dict[str, Any], state: AppState = Depends(get_state),
                      p: Principal = Depends(require("admin"))):
    try:
        lay = Layout.from_dict(layout)
    except Exception as e:
        raise HTTPException(400, f"invalid layout: {e}")
    state.engine.replace_layout(lay)
    state.db.save_layout(lay.name, lay.to_dict())
    state.events.emit("info", "api", f"Layout '{lay.name}' saved by {p.username}", {})
    return {"ok": True, "name": lay.name}


@router.get("/layouts")
async def list_layouts(state: AppState = Depends(get_state),
                       p: Principal = Depends(current_principal)):
    return {"layouts": state.db.list_layouts()}


@router.post("/layout/load/{name}")
async def load_layout(name: str, state: AppState = Depends(get_state),
                      p: Principal = Depends(require("admin"))):
    data = state.db.load_layout(name)
    if data is None:
        raise HTTPException(404, "layout not found")
    state.engine.replace_layout(Layout.from_dict(data))
    return {"ok": True}


# ---------------------------------------------------------------------------
# Locomotives

@router.get("/locos")
async def list_locos(state: AppState = Depends(get_state),
                     p: Principal = Depends(current_principal)):
    return [l.to_dict() for l in state.engine.locos.values()]


@router.put("/locos/{loco_id}")
async def upsert_loco(loco_id: str, req: LocoUpsert, state: AppState = Depends(get_state),
                      p: Principal = Depends(require("operator"))):
    profile = LocoProfile(id=loco_id, **req.model_dump())
    state.engine.add_loco(profile)
    state.db.save_loco(loco_id, profile.to_dict())
    state.events.emit("info", "api", f"Loco profile saved: {profile.name}", {})
    return {"ok": True}


@router.delete("/locos/{loco_id}")
async def delete_loco(loco_id: str, state: AppState = Depends(get_state),
                      p: Principal = Depends(require("operator"))):
    if not state.engine.remove_loco(loco_id):
        raise HTTPException(409, "loco in use by a train or unknown")
    state.db.delete_loco(loco_id)
    return {"ok": True}


# ---------------------------------------------------------------------------
# Trains & control

@router.get("/trains")
async def list_trains(state: AppState = Depends(get_state),
                      p: Principal = Depends(current_principal)):
    return state.engine.live_state()["trains"]


@router.post("/trains")
async def spawn_train(req: SpawnTrainRequest, state: AppState = Depends(get_state),
                      p: Principal = Depends(require("operator"))):
    try:
        train = state.engine.spawn_train(req.name, req.loco_ids, req.element_id,
                                         req.offset_mm, req.stock_length_mm,
                                         req.load_factor)
    except ValueError as e:
        raise HTTPException(400, str(e))
    return {"id": train.id}


@router.delete("/trains/{train_id}")
async def remove_train(train_id: str, state: AppState = Depends(get_state),
                       p: Principal = Depends(require("operator"))):
    if not state.engine.remove_train(train_id):
        raise HTTPException(404, "train not found")
    return {"ok": True}


def _guard_train(state: AppState, p: Principal, train_id: str) -> None:
    if train_id not in state.engine.trains:
        raise HTTPException(404, "train not found")
    if not state.sessions.can_control(train_id, p.username) and p.role != "admin":
        raise HTTPException(423, "train is locked by another operator")


@router.post("/trains/{train_id}/throttle")
async def set_throttle(train_id: str, req: ThrottleRequest,
                       state: AppState = Depends(get_state),
                       p: Principal = Depends(require("operator"))):
    _guard_train(state, p, train_id)
    state.sessions.acquire_train(train_id, p.username)
    try:
        state.engine.set_throttle(train_id, req.step, req.direction)
    except (KeyError, ValueError) as e:
        raise HTTPException(400, str(e))
    return {"ok": True}


@router.post("/trains/{train_id}/function")
async def set_function(train_id: str, req: FunctionRequest,
                       state: AppState = Depends(get_state),
                       p: Principal = Depends(require("operator"))):
    _guard_train(state, p, train_id)
    try:
        state.engine.set_function(train_id, req.function, req.on)
    except (KeyError, ValueError) as e:
        raise HTTPException(400, str(e))
    return {"ok": True}


@router.post("/trains/{train_id}/estop")
async def estop_train(train_id: str, state: AppState = Depends(get_state),
                      p: Principal = Depends(require("operator"))):
    state.engine.emergency_stop_train(train_id)
    return {"ok": True}


@router.post("/trains/{train_id}/acquire")
async def acquire_train(train_id: str, state: AppState = Depends(get_state),
                        p: Principal = Depends(require("operator"))):
    if not state.sessions.acquire_train(train_id, p.username):
        raise HTTPException(423, "train locked by another operator")
    return {"ok": True}


@router.post("/trains/{train_id}/release")
async def release_train(train_id: str, state: AppState = Depends(get_state),
                        p: Principal = Depends(require("operator"))):
    force = p.role == "admin"
    if not state.sessions.release_train(train_id, p.username, force=force):
        raise HTTPException(423, "train locked by another operator")
    return {"ok": True}


# ---------------------------------------------------------------------------
# Points, routes, signals

@router.post("/points/{point_id}")
async def throw_point(point_id: str, req: PointRequest,
                      state: AppState = Depends(get_state),
                      p: Principal = Depends(require("operator"))):
    decision = state.engine.throw_point(point_id, req.position)
    if not decision.ok:
        raise HTTPException(409, decision.reason)
    return {"ok": True}


@router.get("/routes")
async def list_routes(state: AppState = Depends(get_state),
                      p: Principal = Depends(current_principal)):
    il = state.engine.interlocking
    return [{"id": r.id, "name": r.name, "entry_signal_id": r.entry_signal_id,
             "active": r.active, "blocks": r.blocks, "points": r.points,
             "conflicts": il.conflicts(r.id)}
            for r in state.engine.layout.routes.values()]


@router.post("/routes/set")
async def set_route(req: RouteRequest, state: AppState = Depends(get_state),
                    p: Principal = Depends(require("operator"))):
    decision = state.engine.set_route(req.route_id, req.train_id)
    if not decision.ok:
        raise HTTPException(409, decision.reason)
    return {"ok": True}


@router.post("/routes/{route_id}/release")
async def release_route(route_id: str, state: AppState = Depends(get_state),
                        p: Principal = Depends(require("operator"))):
    if not state.engine.release_route(route_id):
        raise HTTPException(409, "route not active")
    return {"ok": True}


# ---------------------------------------------------------------------------
# Emergency stop, simulation control, health

@router.post("/estop")
async def global_estop(state: AppState = Depends(get_state),
                       p: Principal = Depends(require("operator"))):
    state.engine.emergency_stop_all(source=f"user:{p.username}")
    return {"ok": True}


@router.post("/estop/reset")
async def reset_estop(state: AppState = Depends(get_state),
                      p: Principal = Depends(require("operator"))):
    state.engine.reset_emergency_stop()
    return {"ok": True}


@router.get("/state")
async def full_state(state: AppState = Depends(get_state),
                     p: Principal = Depends(current_principal)):
    return state.engine.live_state()


@router.get("/health")
async def health(state: AppState = Depends(get_state)):
    return state.engine.health()


@router.get("/metrics")
async def metrics(state: AppState = Depends(get_state),
                  p: Principal = Depends(current_principal)):
    m = state.engine.metrics()
    m["ws_clients"] = len(state.ws_clients)
    m["sessions"] = state.sessions.active()
    return m


@router.post("/simulation/mode")
async def set_sim_mode(autorun: bool, state: AppState = Depends(get_state),
                       p: Principal = Depends(require("admin"))):
    state.engine.autorun = autorun
    state.events.emit("info", "system",
                      f"Simulation autorun {'on' if autorun else 'off (deterministic)'}", {})
    return {"ok": True, "autorun": autorun}


@router.post("/simulation/step")
async def sim_step(req: StepRequest, state: AppState = Depends(get_state),
                   p: Principal = Depends(require("operator"))):
    state.engine.step_many(req.ticks, req.dt)
    return {"ok": True, "sim_time": state.engine.sim_time}


@router.post("/simulation/fault/point/{point_id}")
async def inject_point_fault(point_id: str, failed: bool = True,
                             state: AppState = Depends(get_state),
                             p: Principal = Depends(require("admin"))):
    pt = state.engine.layout.turnouts.get(point_id)
    if pt is None:
        raise HTTPException(404, "point not found")
    state.engine.interlocking.fail_point(point_id, failed)
    cs = state.engine.cs
    if hasattr(cs, "inject_turnout_failure"):
        cs.inject_turnout_failure(pt.accessory_address, failed)
    return {"ok": True}


# ---------------------------------------------------------------------------
# Events, cameras, sessions

@router.get("/events")
async def events(limit: int = 200, level: Optional[str] = None,
                 state: AppState = Depends(get_state),
                 p: Principal = Depends(current_principal)):
    return state.events.recent(limit=min(limit, 1000), level=level)


@router.get("/sessions")
async def sessions(state: AppState = Depends(get_state),
                   p: Principal = Depends(require("admin"))):
    return state.sessions.active()


@router.get("/cameras")
async def list_cameras(state: AppState = Depends(get_state),
                       p: Principal = Depends(current_principal)):
    return state.engine.layout.cameras


@router.put("/cameras/{cam_id}")
async def upsert_camera(cam_id: str, req: CameraUpsert,
                        state: AppState = Depends(get_state),
                        p: Principal = Depends(require("operator"))):
    cams = state.engine.layout.cameras
    cams[:] = [c for c in cams if c.get("id") != cam_id]
    cams.append(req.model_dump())
    state.db.save_layout(state.engine.layout.name, state.engine.layout.to_dict())
    return {"ok": True}
