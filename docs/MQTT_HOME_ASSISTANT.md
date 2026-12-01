# Home Assistant integration (MQTT)

Enable with `RCC_MQTT_ENABLED=true` and broker settings. The integration is
fully optional: if the broker is unreachable the railway operates normally and
the client retries every 15 s.

## Discovery

On connect, RCC publishes Home Assistant MQTT discovery configs under
`homeassistant/` (configurable via `RCC_HA_DISCOVERY_PREFIX`):

- `binary_sensor.rcc_block_<BLOCK>` — block occupancy (`OCCUPIED`/`CLEAR`, device class *occupancy*)
- `sensor.rcc_signal_<ID>` — signal aspect (`red`/`yellow`/`double_yellow`/`green`)
- `switch.rcc_point_<ID>` — point control + state (`normal`/`reverse`)
- `switch.rcc_estop` — global emergency stop control + state

All entities attach to a single device "Railway Control Centre".

## Topic reference (base `rcc/`)

### State (published, retained unless noted)

| Topic | Payload |
|---|---|
| `rcc/status` | `online` / `offline` (last will) |
| `rcc/system/estop` | `ON` / `OFF` |
| `rcc/system/health` | JSON `{trains, estop}` |
| `rcc/block/<BLOCK>/state` | `OCCUPIED` / `CLEAR` |
| `rcc/point/<ID>/state` | `normal` / `reverse` / `failed` |
| `rcc/signal/<ID>/state` | `red` / `yellow` / `double_yellow` / `green` |
| `rcc/train/<ID>/speed` | scale mph (not retained) |
| `rcc/train/<ID>/block` | current block id |
| `rcc/train/<ID>/estop` | `ON` / `OFF` |

### Commands (subscribed)

| Topic | Payload | Effect |
|---|---|---|
| `rcc/cmd/estop` | `ON` / `OFF` | global e-stop / reset |
| `rcc/cmd/point/<ID>` | `normal` / `reverse` | throw point (interlocking enforced) |
| `rcc/cmd/train/<ID>/throttle` | `{"step": 0-127, "direction": 1\|-1}` | set throttle |
| `rcc/cmd/train/<ID>/estop` | `ON` | per-train e-stop |

Commands that violate interlocking or train locking are rejected and logged.

## Example automation

```yaml
automation:
  - alias: "All stop when alarm armed"
    trigger:
      - platform: state
        entity_id: alarm_control_panel.home
        to: armed_away
    action:
      - service: mqtt.publish
        data:
          topic: rcc/cmd/estop
          payload: "ON"
```
