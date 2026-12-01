"""Authentication and role-based access control.

* PBKDF2-HMAC-SHA256 password hashing (no external dependency)
* JWT access tokens (HS256)
* Roles: viewer (read-only), operator (drive trains), admin (everything)
* Operator control locking is enforced in the API layer via the session
  registry (see app/api/deps.py)
"""
from __future__ import annotations

import hashlib
import hmac
import os
import time
import uuid
from dataclasses import dataclass
from typing import Optional

import jwt

ROLE_RANK = {"viewer": 0, "operator": 1, "admin": 2}


def hash_password(password: str, salt: Optional[bytes] = None) -> str:
    salt = salt or os.urandom(16)
    dk = hashlib.pbkdf2_hmac("sha256", password.encode(), salt, 120_000)
    return f"{salt.hex()}${dk.hex()}"


def verify_password(password: str, stored: str) -> bool:
    try:
        salt_hex, dk_hex = stored.split("$", 1)
    except ValueError:
        return False
    dk = hashlib.pbkdf2_hmac("sha256", password.encode(), bytes.fromhex(salt_hex), 120_000)
    return hmac.compare_digest(dk.hex(), dk_hex)


@dataclass
class Principal:
    username: str
    role: str
    session_id: str


class AuthService:
    def __init__(self, db, secret_key: str, token_ttl_minutes: int = 720):
        self.db = db
        self.secret_key = secret_key
        self.token_ttl = token_ttl_minutes * 60

    def ensure_bootstrap_admin(self, username: str, password: str) -> None:
        if not self.db.get_user(username):
            self.db.upsert_user(username, hash_password(password), "admin")

    def create_user(self, username: str, password: str, role: str) -> None:
        if role not in ROLE_RANK:
            raise ValueError(f"invalid role {role}")
        if self.db.get_user(username):
            raise ValueError("user exists")
        self.db.upsert_user(username, hash_password(password), role)

    def authenticate(self, username: str, password: str) -> Optional[Principal]:
        row = self.db.get_user(username)
        if not row or not verify_password(password, row["password_hash"]):
            return None
        return self._issue(row["username"], row["role"])

    def _issue(self, username: str, role: str) -> Principal:
        return Principal(username=username, role=role, session_id=uuid.uuid4().hex[:12])

    def token_for(self, principal: Principal) -> str:
        now = int(time.time())
        payload = {"sub": principal.username, "role": principal.role,
                   "sid": principal.session_id, "iat": now, "exp": now + self.token_ttl}
        return jwt.encode(payload, self.secret_key, algorithm="HS256")

    def verify_token(self, token: str) -> Optional[Principal]:
        try:
            payload = jwt.decode(token, self.secret_key, algorithms=["HS256"])
        except jwt.PyJWTError:
            return None
        return Principal(username=payload["sub"], role=payload.get("role", "viewer"),
                         session_id=payload.get("sid", ""))


def require_role(principal: Principal, minimum: str) -> bool:
    return ROLE_RANK.get(principal.role, -1) >= ROLE_RANK.get(minimum, 99)
