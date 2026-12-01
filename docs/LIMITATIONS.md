# Known limitations and remaining work

Honest boundaries of the current release.

## Deliberate boundaries (by design)

- **No physical DCC hardware yet.** The only command-station implementation is
  the simulator. A physical DCC-EX adapter implements `hardware/base.py:
  CommandStation` (serial `<...>` framing) and is selected by configuration;
  no application code changes required. Physical e-stop circuitry must be
  independent of software — see docs/ARCHITECTURE.md "Safety position".
- **Cameras are integration points.** The panel embeds MJPEG image endpoints
  and stores per-location associations. RTSP streams need a gateway on the LAN
  (e.g. MediaMTX converting RTSP → HLS/MJPEG); RCC deliberately does not
  transcode video.

## Current simplifications

- **SQLite only.** PostgreSQL is architecturally prepared for (small SQL access
  surface in `persistence/db.py`) but not yet wired; SQLite is sufficient for a
  single-operator railway.
- **Signal logic is absolute-block with 4-aspect lookahead.** There is no
  flashing-aspect or shunt-aspect support; signals require an established route
  to clear. Trains driven manually past red are logged as SPAD events.
- **Routes are static definitions** in the layout data, not auto-computed from
  entry/exit selection. Conflicts are computed from shared blocks/points.
- **Collision model:** movement into an occupied block is prevented (wheel-stop
  at the boundary); there is no physics-level collision within a block.
- **Reverse signalling:** SPAD detection applies to forward moves; reverse
  (shunting) moves are unsignalled, as is common on model railways.
- **Timetables/scheduled services** are not yet implemented; the scenario
  runner and deterministic stepping provide the hooks for them.
- **Consists** are modelled (multi-loco trains use the lead loco's physics);
  independent function mapping per consist member is not yet exposed.

## Roadmap

1. Physical DCC-EX serial adapter + validation rig
2. Timetable/scheduler driving route setting and throttles
3. PostgreSQL storage backend
4. MediaMTX sidecar for first-class RTSP camera tiles
5. Layout editor: rotate/duplicate tools, route editor UI (routes are
   editable via the layout JSON today)
