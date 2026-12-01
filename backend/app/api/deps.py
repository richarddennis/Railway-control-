"""Shared application state, auth dependencies and the session registry."""
from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Any, Optional

from fastapi import Depends, HTTPException, Request, WebSocket
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from ..auth.security import AuthService, Principal, require_role
from ..core.events import EventLog
from ..core.simulation import SimulationEngine
from ..persistence.db import Database
from ..config import Settings

_bearer = HTTPBearer(auto_error=False)


@dataclass
class Session:
    session_id: str
    username: str
    role: str
    connected_at: float = field(default_factory=time.time)
    last_seen: float = field(default_factory=time.time)
    ws_count: int = 0


class SessionRegistry:
    """Tracks operator sessions; drives control locking and disconnect policy."""

    def __init__(self, engine: SimulationEngine, events: EventLog,
                 disconnect_policy: str = "keep"):
        self.engine = engine
        self.events = events
        self.disconnect_policy = disconnect_policy
        self.sessions: dict[str, Session] = {}

    def open(self, principal: Principal) -> Session:
        s = self.sessions.get(principal.session_id)
        if s is None:
            s = Session(session_id=principal.session_id, username=principal.username,
                        role=principal.role)
            self.sessions[principal.session_id] = s
        s.ws_count += 1
        s.last_seen = time.time()
        return s

    def close(self, principal: Principal) -> None:
        s = self.sessions.get(principal.session_id)
        if s is None:
            return
        s.ws_count = max(0, s.ws_count - 1)
        if s.ws_count == 0:
            self.sessions.pop(principal.session_id, None)
            self.events.emit("info", "auth",
                             f"Operator '{s.username}' disconnected", {})
            if self.disconnect_policy == "stop":
                for t in self.engine.trains.values():
                    if t.locked_by == s.username:
                        self.engine.emergency_stop_train(t.id)
                        t.locked_by = None
                self.events.emit("warning", "system",
                                 f"Trains of '{s.username}' stopped (disconnect policy)", {})

    def heartbeat(self, principal: Principal) -> None:
        s = self.sessions.get(principal.session_id)
        if s:
            s.last_seen = time.time()

    def active(self) -> list[dict[str, Any]]:
        return [{"username": s.username, "role": s.role,
                 "connected_at": s.connected_at, "ws": s.ws_count}
                for s in self.sessions.values()]

    # -- control locking -----------------------------------------------------
    def acquire_train(self, train_id: str, username: str) -> bool:
        train = self.engine.trains.get(train_id)
        if train is None:
            return False
        if train.locked_by in (None, username):
            train.locked_by = username
            return True
        return False

    def release_train(self, train_id: str, username: str, force: bool = False) -> bool:
        train = self.engine.trains.get(train_id)
        if train is None:
            return False
        if train.locked_by == username or force:
            train.locked_by = None
            return True
        return False

    def can_control(self, train_id: str, username: str) -> bool:
        train = self.engine.trains.get(train_id)
        if train is None:
            return False
        return train.locked_by in (None, username)


class AppState:
    def __init__(self, settings: Settings, engine: SimulationEngine,
                 db: Database, auth: AuthService, events: EventLog):
        self.settings = settings
        self.engine = engine
        self.db = db
        self.auth = auth
        self.events = events
        self.sessions = SessionRegistry(engine, events, settings.disconnect_policy)
        self.mqtt = None        # attached when enabled
        self.ws_clients: set = set()


def get_state(request: Request) -> AppState:
    return request.app.state.app_state


async def current_principal(
        creds: Optional[HTTPAuthorizationCredentials] = Depends(_bearer),
        state: AppState = Depends(get_state)) -> Principal:
    if creds is None:
        raise HTTPException(401, "authentication required")
    p = state.auth.verify_token(creds.credentials)
    if p is None:
        raise HTTPException(401, "invalid or expired token")
    state.sessions.heartbeat(p)
    return p


def require(minimum_role: str):
    async def checker(p: Principal = Depends(current_principal)) -> Principal:
        if not require_role(p, minimum_role):
            raise HTTPException(403, f"requires {minimum_role} role")
        return p
    return checker


async def ws_principal(websocket: WebSocket, state: AppState) -> Optional[Principal]:
    token = websocket.query_params.get("token", "")
    if not token:
        auth = websocket.headers.get("authorization", "")
        if auth.startswith("Bearer "):
            token = auth[7:]
    return state.auth.verify_token(token) if token else None
