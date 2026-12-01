# Performance & Test Report

All measurements taken on the development sandbox (Linux x86-64, Python 3.12,
single container-class CPU allocation). Numbers are reproducible with the
commands given in each section.

## Simulation engine — deterministic mode

The engine runs independently of any web client. Measured by driving the
engine directly (`autorun=False`, `engine.step()` in a loop) with 10 trains
simultaneously in motion on the demo layout:

| Metric | Value |
|---|---|
| Throughput | **≈ 6,000 ticks / second** |
| Mean tick cost | **≈ 0.165 ms** |
| Tick budget at 20 Hz | 50 ms |
| Headroom | > 99 % |

Reproduce: `pytest backend/tests/test_ws_persistence_stress.py::test_stress_many_trains -q`

## Live server — tick latency under load

Measured from `/api/metrics` on a running server (20 Hz tick, 10 Hz broadcast,
persistence + event log + WebSocket fan-out all active).

Scenario: stress scenario active (8 trains), every train driven at step 100
until the interlocking held them — the worst realistic case, with trains
repeatedly pressing against occupied blocks, buffer stops, and trailing
points:

| Metric | Before held-train fix | After |
|---|---|---|
| Mean tick | 14.9 ms | **0.075 ms** |
| Max tick | 2,007 ms | **0.85 ms** |

The pre-fix max was caused by an event storm: a held train re-crossed the
blocking boundary every tick, emitting an event that forced a SQLite write
(with an O(n) table trim per insert) plus a WebSocket broadcast task. Fixes:

1. **Held-train state** — a train stopped by a boundary, failed/trailing point
   or occupied block is marked `held`; physics is skipped and the block
   condition is re-checked quietly each tick until it clears, the direction
   changes, or the throttle is zeroed. One event on hold, one on release.
2. **Event-log trim amortisation** — the events table has an index on `ts` and
   the 5,000-row bound sweep runs every 100 inserts instead of every insert.

## Frontend

| Metric | Value |
|---|---|
| JS bundle | 171 KB (55 KB gzipped) |
| CSS bundle | 5 KB |
| Track rendering | Canvas 2D, `requestAnimationFrame`, incremental state from WebSocket diffs |
| State updates | 10 Hz server broadcast; rendering decoupled from sim timing |

The canvas redraws only on animation frames; simulation timing is entirely
server-side, so a slow client cannot affect the railway.

## Automated test suite

**51 tests, all passing** (`cd backend && python3 -m pytest tests/ -q`, ≈ 3 s):

| File | Tests | Coverage |
|---|---|---|
| `test_physics.py` | 8 | accel/brake curves, DCC step mapping, scale speed (1:76), load penalty, gradients, stopping distance |
| `test_movement.py` | 9 | port-to-port movement, buffer stops, facing/trailing points, failed points, multi-block occupancy, occupied-block protection, reverse retrace |
| `test_interlocking.py` | 13 | route set/release, conflicts, point locking, sequential release, 4-aspect signals, call-on, failed-point handling |
| `test_api.py` | 13 | auth/JWT, roles, users, throttles, train locking (423), points, routes, e-stop/reset, locos, layouts |
| `test_ws_persistence_stress.py` | 8 | WebSocket auth/snapshot/control/reconnect, restart recovery, MQTT command handling, stress throughput |

## Known performance limits

- SQLite is single-writer; adequate for the intended single-operator-desk
  deployment. PostgreSQL migration path is documented in `docs/LIMITATIONS.md`.
- WebSocket broadcast is full-state at 10 Hz; on very large custom layouts
  (hundreds of elements) a delta protocol would reduce bandwidth.
- The stress scenario (8 trains) uses ≈ 0.15 % of the tick budget; layouts an
  order of magnitude larger have not been profiled.
