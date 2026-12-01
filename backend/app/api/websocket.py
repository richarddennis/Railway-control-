"""WebSocket real-time channel.

On connect the client receives a full snapshot (layout + live state), then
incremental live-state broadcasts and events.  Clients may also issue
control commands over the socket.  The simulation never depends on any
client being connected; reconnecting clients simply receive the current
authoritative state again.
"""
from __future__ import annotations

import asyncio
import json
from typing import Any

from fastapi import WebSocket, WebSocketDisconnect

from .deps import AppState, ws_principal


class WsHub:
    def __init__(self, state: AppState):
        self.state = state
        self.clients: set[WebSocket] = set()
        self._lock = asyncio.Lock()

    async def broadcast(self, message: dict[str, Any]) -> None:
        if not self.clients:
            return
        payload = json.dumps(message)
        dead = []
        for ws in list(self.clients):
            try:
                await ws.send_text(payload)
            except Exception:
                dead.append(ws)
        for ws in dead:
            self.clients.discard(ws)


async def websocket_endpoint(websocket: WebSocket, state: AppState, hub: WsHub):
    principal = await ws_principal(websocket, state)
    if principal is None:
        await websocket.close(code=4401)
        return
    await websocket.accept()
    state.sessions.open(principal)
    hub.clients.add(websocket)
    state.ws_clients.add(websocket)
    engine = state.engine

    # authoritative snapshot on (re)connect
    await websocket.send_text(json.dumps({
        "type": "snapshot",
        "you": {"username": principal.username, "role": principal.role},
        "layout": engine.layout.to_dict(),
        "locos": [l.to_dict() for l in engine.locos.values()],
        "state": engine.live_state(),
        "events": state.events.recent(100),
    }))

    try:
        while True:
            raw = await websocket.receive_text()
            try:
                msg = json.loads(raw)
            except json.JSONDecodeError:
                continue
            await _handle_client_message(msg, principal, state, websocket)
    except WebSocketDisconnect:
        pass
    except Exception:
        import logging
        logging.getLogger("rcc.ws").exception("websocket session error")
    finally:
        hub.clients.discard(websocket)
        state.ws_clients.discard(websocket)
        state.sessions.close(principal)


async def _handle_client_message(msg: dict, principal, state: AppState, ws: WebSocket):
    action = msg.get("action")
    engine = state.engine
    role_ok = principal.role in ("operator", "admin")

    async def reply(ok: bool, **extra):
        await ws.send_text(json.dumps({"type": "ack", "action": action,
                                       "ok": ok, **extra}))

    if action == "ping":
        await reply(True)
        return

    if not role_ok:
        await reply(False, error="insufficient role")
        return

    try:
        if action == "throttle":
            tid = msg["train_id"]
            if not state.sessions.can_control(tid, principal.username):
                await reply(False, error="train locked by another operator")
                return
            state.sessions.acquire_train(tid, principal.username)
            engine.set_throttle(tid, int(msg.get("step", 0)),
                                msg.get("direction"))
        elif action == "function":
            engine.set_function(msg["train_id"], int(msg["function"]), bool(msg["on"]))
        elif action == "estop_train":
            engine.emergency_stop_train(msg["train_id"])
        elif action == "estop":
            engine.emergency_stop_all(source=f"ws:{principal.username}")
        elif action == "estop_reset":
            engine.reset_emergency_stop()
        elif action == "point":
            d = engine.throw_point(msg["point_id"], msg["position"])
            if not d.ok:
                await reply(False, error=d.reason)
                return
        elif action == "route_set":
            d = engine.set_route(msg["route_id"], msg.get("train_id"))
            if not d.ok:
                await reply(False, error=d.reason)
                return
        elif action == "route_release":
            engine.release_route(msg["route_id"])
        else:
            await reply(False, error=f"unknown action {action}")
            return
    except (KeyError, ValueError) as e:
        await reply(False, error=str(e))
        return
    await reply(True)
