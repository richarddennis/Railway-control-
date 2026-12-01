"""MQTT / Home Assistant integration.

Publishes railway state to MQTT with Home Assistant discovery, and accepts
permitted commands on ``<base>/cmd/#``.  Fully optional: if the broker is
unreachable the integration retries in the background and the railway keeps
running normally.

Topic map (base = RCC_MQTT_BASE_TOPIC, default "rcc"):
  rcc/status                             online|offline (LWT)
  rcc/system/estop                       ON|OFF
  rcc/system/health                      JSON health summary
  rcc/block/<block>/state                OCCUPIED|CLEAR
  rcc/point/<id>/state                   normal|reverse|failed
  rcc/signal/<id>/state                  red|yellow|double_yellow|green
  rcc/train/<id>/speed                   scale mph
  rcc/train/<id>/block                   block id
  rcc/train/<id>/estop                   ON|OFF
  rcc/event                              last event JSON
Commands:
  rcc/cmd/estop                          "ON" (estop) | "OFF" (reset)
  rcc/cmd/point/<id>                     "normal" | "reverse"
  rcc/cmd/train/<id>/throttle            JSON {"step": 0..126, "direction": 1|-1}
  rcc/cmd/train/<id>/estop               "ON"
"""
from __future__ import annotations

import asyncio
import json
from typing import Any, Optional

from ..config import Settings
from ..core.events import EventLog
from ..core.simulation import SimulationEngine


class MqttIntegration:
    def __init__(self, settings: Settings, engine: SimulationEngine, events: EventLog):
        self.settings = settings
        self.engine = engine
        self.events = events
        self.base = settings.mqtt_base_topic.rstrip("/")
        self._task: Optional[asyncio.Task] = None
        self._last_published: dict[str, str] = {}
        self.available = False

    async def start(self) -> None:
        self._task = asyncio.create_task(self._run())

    async def stop(self) -> None:
        if self._task:
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass

    # ------------------------------------------------------------------
    async def _run(self) -> None:
        try:
            import aiomqtt
        except ImportError:
            self.events.emit("warning", "mqtt",
                             "aiomqtt not installed; MQTT integration disabled", {})
            return
        while True:
            try:
                kwargs: dict[str, Any] = {}
                if self.settings.mqtt_username:
                    kwargs["username"] = self.settings.mqtt_username
                    kwargs["password"] = self.settings.mqtt_password
                async with aiomqtt.Client(
                        self.settings.mqtt_host, self.settings.mqtt_port,
                        will=aiomqtt.Will(topic=f"{self.base}/status",
                                          payload="offline", retain=True),
                        **kwargs) as client:
                    self.available = True
                    self.events.emit("info", "mqtt",
                                     f"Connected to MQTT broker {self.settings.mqtt_host}", {})
                    await client.publish(f"{self.base}/status", "online", retain=True)
                    await self._publish_discovery(client)
                    await client.subscribe(f"{self.base}/cmd/#")
                    async with asyncio.TaskGroup() as tg:
                        tg.create_task(self._listen(client))
                        tg.create_task(self._publish_loop(client))
            except asyncio.CancelledError:
                raise
            except Exception as e:
                if self.available:
                    self.events.emit("warning", "mqtt",
                                     f"MQTT connection lost: {e}", {})
                self.available = False
                await asyncio.sleep(15)     # backoff; railway keeps running

    # ------------------------------------------------------------------
    async def _listen(self, client) -> None:
        async for message in client.messages:
            topic = str(message.topic)
            payload = message.payload.decode(errors="replace").strip()
            try:
                self._handle_command(topic, payload)
            except Exception as e:
                self.events.emit("warning", "mqtt",
                                 f"MQTT command rejected ({topic}): {e}", {})

    def _handle_command(self, topic: str, payload: str) -> None:
        prefix = f"{self.base}/cmd/"
        if not topic.startswith(prefix):
            return
        rest = topic[len(prefix):]
        engine = self.engine
        if rest == "estop":
            if payload.upper() == "ON":
                engine.emergency_stop_all(source="mqtt")
            else:
                engine.reset_emergency_stop()
            return
        parts = rest.split("/")
        if parts[0] == "point" and len(parts) == 2:
            engine.throw_point(parts[1], payload)
        elif parts[0] == "train" and len(parts) == 3:
            train_id, cmd = parts[1], parts[2]
            if cmd == "throttle":
                data = json.loads(payload)
                engine.set_throttle(train_id, int(data.get("step", 0)),
                                    data.get("direction"), source="mqtt")
            elif cmd == "estop" and payload.upper() == "ON":
                engine.emergency_stop_train(train_id)

    # ------------------------------------------------------------------
    async def _publish_loop(self, client) -> None:
        while True:
            state = self.engine.live_state()
            await self._publish_diff(client, state)
            await asyncio.sleep(1.0)

    async def _pub(self, client, topic: str, payload: str, retain: bool = True) -> None:
        if self._last_published.get(topic) == payload:
            return
        self._last_published[topic] = payload
        await client.publish(topic, payload, retain=retain)

    async def _publish_diff(self, client, state: dict[str, Any]) -> None:
        await self._pub(client, f"{self.base}/system/estop",
                        "ON" if state["global_estop"] else "OFF")
        health = {"trains": len(state["trains"]), "estop": state["global_estop"]}
        await self._pub(client, f"{self.base}/system/health", json.dumps(health))
        for block, trains in state["occupancy_all"].items():
            await self._pub(client, f"{self.base}/block/{block}/state",
                            "OCCUPIED" if trains else "CLEAR")
        for pid, t in state["turnouts"].items():
            val = "failed" if t["failed"] else t["position"]
            await self._pub(client, f"{self.base}/point/{pid}/state", val)
        for sid, aspect in state["signals"].items():
            await self._pub(client, f"{self.base}/signal/{sid}/state", aspect)
        for tr in state["trains"]:
            tid = tr["id"]
            await self._pub(client, f"{self.base}/train/{tid}/speed",
                            str(tr["scale_mph"]), retain=False)
            if tr["block"]:
                await self._pub(client, f"{self.base}/train/{tid}/block", tr["block"])
            await self._pub(client, f"{self.base}/train/{tid}/estop",
                            "ON" if tr["estop"] else "OFF")

    # ------------------------------------------------------------------
    async def _publish_discovery(self, client) -> None:
        """Home Assistant MQTT discovery for blocks, points, signals, trains."""
        ha = self.settings.mqtt_ha_prefix.rstrip("/")
        dev = {"identifiers": ["rcc"], "name": "Railway Control Centre",
               "manufacturer": "RCC", "model": "OO DCC Simulator"}
        for block in self.engine.layout.block_ids():
            cfg = {
                "name": f"Block {block}", "unique_id": f"rcc_block_{block}",
                "state_topic": f"{self.base}/block/{block}/state",
                "payload_on": "OCCUPIED", "payload_off": "CLEAR",
                "device_class": "occupancy", "device": dev,
            }
            await client.publish(f"{ha}/binary_sensor/rcc_block_{block}/config",
                                 json.dumps(cfg), retain=True)
        for sid, sig in self.engine.layout.signals.items():
            cfg = {
                "name": f"Signal {sig.name or sid}", "unique_id": f"rcc_signal_{sid}",
                "state_topic": f"{self.base}/signal/{sid}/state", "device": dev,
            }
            await client.publish(f"{ha}/sensor/rcc_signal_{sid}/config",
                                 json.dumps(cfg), retain=True)
        for pid, pt in self.engine.layout.turnouts.items():
            cfg = {
                "name": f"Point {pt.name or pid}", "unique_id": f"rcc_point_{pid}",
                "state_topic": f"{self.base}/point/{pid}/state",
                "command_topic": f"{self.base}/cmd/point/{pid}",
                "payload_on": "reverse", "payload_off": "normal",
                "state_on": "reverse", "state_off": "normal", "device": dev,
            }
            await client.publish(f"{ha}/switch/rcc_point_{pid}/config",
                                 json.dumps(cfg), retain=True)
        estop_cfg = {
            "name": "Railway Emergency Stop", "unique_id": "rcc_estop",
            "state_topic": f"{self.base}/system/estop",
            "command_topic": f"{self.base}/cmd/estop",
            "payload_on": "ON", "payload_off": "OFF", "device": dev,
        }
        await client.publish(f"{ha}/switch/rcc_estop/config",
                             json.dumps(estop_cfg), retain=True)
