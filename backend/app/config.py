"""Application configuration, loaded from environment variables."""
from __future__ import annotations

import os
from dataclasses import dataclass, field


def _bool(name: str, default: bool) -> bool:
    v = os.environ.get(name)
    if v is None:
        return default
    return v.strip().lower() in ("1", "true", "yes", "on")


@dataclass
class Settings:
    # Core
    environment: str = os.environ.get("RCC_ENV", "development")  # development | production
    secret_key: str = os.environ.get("RCC_SECRET_KEY", "dev-only-secret-change-me")
    token_ttl_minutes: int = int(os.environ.get("RCC_TOKEN_TTL_MINUTES", "720"))
    data_dir: str = os.environ.get("RCC_DATA_DIR", "data")
    database_url: str = os.environ.get("RCC_DATABASE_URL", "")  # empty -> sqlite in data_dir

    # Simulation
    sim_tick_hz: float = float(os.environ.get("RCC_SIM_TICK_HZ", "20"))
    broadcast_hz: float = float(os.environ.get("RCC_BROADCAST_HZ", "10"))
    snapshot_interval_s: float = float(os.environ.get("RCC_SNAPSHOT_INTERVAL_S", "5"))
    load_demo_layout: bool = _bool("RCC_DEMO_LAYOUT", True)

    # Behaviour on operator disconnect: "keep" trains running or "stop" them
    disconnect_policy: str = os.environ.get("RCC_DISCONNECT_POLICY", "keep")

    # MQTT / Home Assistant
    mqtt_enabled: bool = _bool("RCC_MQTT_ENABLED", False)
    mqtt_host: str = os.environ.get("RCC_MQTT_HOST", "localhost")
    mqtt_port: int = int(os.environ.get("RCC_MQTT_PORT", "1883"))
    mqtt_username: str = os.environ.get("RCC_MQTT_USERNAME", "")
    mqtt_password: str = os.environ.get("RCC_MQTT_PASSWORD", "")
    mqtt_base_topic: str = os.environ.get("RCC_MQTT_BASE_TOPIC", "rcc")
    mqtt_ha_prefix: str = os.environ.get("RCC_HA_DISCOVERY_PREFIX", "homeassistant")

    # Networking
    host: str = os.environ.get("RCC_HOST", "0.0.0.0")
    port: int = int(os.environ.get("RCC_PORT", "8000"))
    cors_origins: list[str] = field(
        default_factory=lambda: [
            o.strip() for o in os.environ.get("RCC_CORS_ORIGINS", "*").split(",") if o.strip()
        ]
    )
    static_dir: str = os.environ.get("RCC_STATIC_DIR", "")  # built frontend, if any

    # Bootstrap admin (change after first login)
    admin_username: str = os.environ.get("RCC_ADMIN_USERNAME", "admin")
    admin_password: str = os.environ.get("RCC_ADMIN_PASSWORD", "admin123")


def get_settings() -> Settings:
    return Settings()
