"""Application entry point: builds and wires the whole platform."""
from __future__ import annotations

import asyncio
import os
import random
from contextlib import asynccontextmanager

from fastapi import FastAPI, WebSocket

from .api.deps import AppState
from .api.routes import router as api_router
from .api.websocket import WsHub, websocket_endpoint
from .auth.security import AuthService
from .config import Settings, get_settings
from .core.events import EventLog
from .core.models import Layout
from .core.simulation import SimulationEngine
from .demo_layout import build_demo_layout, demo_locos, populate_demo_trains
from .hardware.simulated_dcc_ex import SimulatedDCCEX
from .mqtt_integration.client import MqttIntegration
from .persistence.db import Database


def build_engine(settings: Settings, db: Database, events: EventLog) -> SimulationEngine:
    # layout: saved "active" layout wins, otherwise the demonstration railway
    layout = None
    active = db.load_snapshot()
    saved_name = None
    if active:
        saved_name = active.get("layout_name")
    if saved_name:
        data = db.load_layout(saved_name)
        if data:
            layout = Layout.from_dict(data)
    if layout is None:
        layout = build_demo_layout()
        db.save_layout(layout.name, layout.to_dict())

    cs = SimulatedDCCEX()
    engine = SimulationEngine(layout, cs, events,
                              tick_hz=settings.sim_tick_hz,
                              broadcast_hz=settings.broadcast_hz)

    # locomotives: demo fleet + any saved custom profiles
    for loco in demo_locos():
        engine.add_loco(loco)
        db.save_loco(loco.id, loco.to_dict())
    for raw in db.load_locos():
        try:
            from .core.models import LocoProfile
            engine.add_loco(LocoProfile.from_dict(raw))
        except Exception:
            continue

    # restore operating state from before the restart
    snap = db.load_snapshot()
    if snap and snap.get("layout_name") == layout.name:
        engine.restore(snap)
    elif settings.load_demo_layout:
        populate_demo_trains(engine)
    return engine


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or get_settings()
    db_path = settings.database_url or os.path.join(settings.data_dir, "rcc.db")
    if db_path.startswith("sqlite:///"):
        db_path = db_path[len("sqlite:///"):]
    db = Database(db_path)
    events = EventLog()
    events.set_persister(db.save_event)
    auth = AuthService(db, settings.secret_key, settings.token_ttl_minutes)
    auth.ensure_bootstrap_admin(settings.admin_username, settings.admin_password)
    engine = build_engine(settings, db, events)
    state = AppState(settings, engine, db, auth, events)
    hub = WsHub(state)
    mqtt = MqttIntegration(settings, engine, events)
    state.mqtt = mqtt

    # broadcast engine state + events to websocket clients
    def on_state(s):
        asyncio.get_event_loop().create_task(hub.broadcast({"type": "state", "state": s}))
    engine.subscribe_state(on_state)
    events.subscribe(lambda ev: asyncio.get_event_loop().create_task(
        hub.broadcast({"type": "event", "event": ev.to_dict()})))

    async def snapshot_loop():
        while True:
            await asyncio.sleep(settings.snapshot_interval_s)
            try:
                db.save_snapshot(engine.snapshot())
            except Exception as e:
                events.emit("warning", "system", f"snapshot failed: {e}", {})

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        await engine.start()
        snap_task = asyncio.create_task(snapshot_loop())
        if settings.mqtt_enabled:
            await mqtt.start()
        yield
        snap_task.cancel()
        db.save_snapshot(engine.snapshot())
        await mqtt.stop()
        await engine.stop()
        db.close()

    app = FastAPI(title="Railway Control Centre", version="1.0.0",
                  lifespan=lifespan)
    app.state.app_state = state

    app.include_router(api_router)

    @app.websocket("/ws")
    async def ws(websocket: WebSocket):
        await websocket_endpoint(websocket, state, hub)

    @app.get("/healthz")
    async def healthz():
        return {"status": "ok"}

    _attach_scenarios(app, state)

    static_dir = settings.static_dir
    if static_dir and os.path.isdir(static_dir):
        from fastapi.staticfiles import StaticFiles
        app.mount("/", StaticFiles(directory=static_dir, html=True), name="static")

    return app


# ---------------------------------------------------------------------------
# Operational test scenarios (used by the demo UI and the stress harness)

def _attach_scenarios(app: FastAPI, state: AppState) -> None:
    from fastapi import Depends, HTTPException
    from .api.deps import get_state, require
    from .auth.security import Principal

    @app.post("/api/scenarios/stress")
    async def scenario_stress(trains: int = 8, ticks: int = 0,
                              st: AppState = Depends(get_state),
                              p: Principal = Depends(require("admin"))):
        """Spin up multiple moving trains, active routes and point moves."""
        engine = st.engine
        rng = random.Random(42)
        free_segments = [s for s in engine.layout.segments.values()]
        loco_ids = list(engine.locos.keys())
        created = 0
        for i in range(max(0, trains - len(engine.trains))):
            for attempt in range(20):
                seg = rng.choice(free_segments)
                try:
                    engine.spawn_train(f"Stress-{i}", [rng.choice(loco_ids)],
                                       seg.id, offset_mm=rng.uniform(0, seg.length_mm / 2))
                    created += 1
                    break
                except ValueError:
                    continue
        for t in engine.trains.values():
            engine.set_throttle(t.id, rng.randint(40, 100), rng.choice([1, -1]))
        for r in list(engine.layout.routes.values())[:4]:
            engine.set_route(r.id)
        if ticks:
            engine.step_many(ticks, 1.0 / engine.tick_hz)
        st.events.emit("warning", "system",
                       f"Stress scenario: {len(engine.trains)} trains running "
                       f"({created} created)", {})
        return {"ok": True, "trains": len(engine.trains)}

    @app.post("/api/scenarios/normal_ops")
    async def scenario_normal(st: AppState = Depends(get_state),
                              p: Principal = Depends(require("operator"))):
        engine = st.engine
        engine.reset_emergency_stop()
        for rid in ("R1", "R5"):
            engine.set_route(rid)
        names = {t.name: t.id for t in engine.trains.values()}
        if "A4 Express" in names:
            engine.set_throttle(names["A4 Express"], 70, 1)
        if "91 Local" in names:
            engine.set_throttle(names["91 Local"], 55, 1)
        return {"ok": True}


app = create_app()
