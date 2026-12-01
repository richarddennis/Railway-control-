# Architecture

## Overview

```
┌────────────────────────────────────────────────────────────────┐
│ Browser clients (desktop / tablet / phone)                     │
│  React SPA  ◀── REST /api/* ──▶  FastAPI                       │
│       ▲     ◀── WebSocket /ws ─▶  (snapshot + live broadcasts) │
└──────┼──────────────────────────────┬──────────────────────────┘
       │                              │
       ▼                              ▼
┌─────────────────┐        ┌────────────────────────┐
│  Auth service   │        │   Simulation engine    │  fixed tick (20 Hz)
│  JWT + roles    │        │  physics · movement ·  │  broadcast 10 Hz
│  sessions/locks │        │  occupancy · events    │
└─────────────────┘        └───────────┬────────────┘
                                       │
                          ┌────────────▼────────────┐
                          │  Interlocking engine    │  routes · point locks
                          │  signal aspects         │  conflict detection
                          └────────────┬────────────┘
                                       │ all hardware commands
                          ┌────────────▼────────────┐
                          │  CommandStation (HAL)   │
                          │  SimulatedDCCEX today   │  physical DCC-EX later
                          └─────────────────────────┘
       ┌──────────────────┴───────────────┐
       ▼                                  ▼
  SQLite store                     MQTT client (optional)
  users · layouts · locos ·        HA discovery · state topics
  snapshots · events               command topics
```

## Design decisions

**The simulation owns the railway.** The engine ticks independently of any
client. Browsers are views onto an authoritative server state; reconnecting
clients receive a full snapshot followed by incremental broadcasts. Frontend
rendering speed has no influence on simulation timing.

**Element graph, not tiles.** The layout is a graph of track segments and
turnouts whose *ports* connect by shared coordinates (2 mm snap). Movement is
resolved port-to-port: facing moves follow the point's set branch, trailing
moves against a set point stop the train, failed points stop all moves, buffer
stops clamp at rail end.

**Trains are arcs on a path.** Each train records element traversals on a
monotonic odometer, so occupancy of multi-block trains falls out naturally and
reverse moves retrace the recorded path. Block occupancy = union of traversal
blocks intersecting the train's length window.

**Interlocking is separate and conservative.** Route setting validates block
occupancy/reservation, point availability (not failed, not locked by another
route) and route conflicts (shared blocks or opposing point requirements),
then reserves blocks and locks points. Release is sequential behind the
passing train. Signals are absolute-block: they only clear with an established
route, and the aspect is computed by scanning the live track ahead
(4-aspect R/Y/YY/G logic).

**Physics is configurable per locomotive.** Speed slews toward the throttle
target at the loco's accel/brake rates, modified by load factor and gradient.
Emergency braking uses a separate, higher rate. Speeds are model mm/s; scale
speeds use the OO 1:76 conversion (1 real mph = 5.882 model mm/s).

**Hardware abstraction.** Every hardware-facing action (throttle, function,
turnout, accessory, e-stop, track power) goes through `CommandStation`.
`SimulatedDCCEX` accepts DCC-EX native protocol commands (`<t …>`, `<F …>`,
`<T …>`, `<!>`), acknowledges them, and supports fault injection (dropped
commands, failed turnouts, link loss). A serial/TCP implementation for a
physical DCC-EX station implements the same interface and replaces it in
configuration only.

**Deterministic mode.** The engine can be stepped manually
(`POST /api/simulation/step`) for reproducible tests; the whole test suite
runs against deterministic stepping.

**Persistence.** SQLite stores users, loco profiles, saved layouts, a periodic
operating snapshot and a bounded event history. On startup the snapshot is
restored with all trains at stand (safe restart).

## Safety position

Software emergency stop is a control function, not a safety-rated device. When
physical hardware is installed, physical e-stop circuitry must remain
independent of software and network availability. The platform additionally
enforces: occupied-block movement protection, interlocked route setting, point
locking under routes and occupancy, invalid-command rejection, and
operator-disconnect policies (`keep` | `stop`).
