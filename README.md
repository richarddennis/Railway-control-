# Railway Control Centre (RCC)

Professional-grade control and simulation platform for an OO-gauge DCC model
railway. Runs a realistic multi-train simulation with signalling and
interlocking, driven from a browser-based control desk anywhere in the world.

**Current release: full simulation mode.** All hardware traffic flows through a
hardware abstraction layer whose only implementation today is a simulated
DCC-EX command station. No physical hardware is touched.

## Features

- Realistic locomotive physics: acceleration/braking curves, momentum, load,
  gradients, decoder speed steps, per-loco profiles (steam/diesel/electric),
  editable and saved profiles
- Live track plan with blocks, occupancy detection, points, 4-aspect signals
  (red / yellow / double yellow / green) computed from the real railway state
- Signalling & interlocking: route reservation, conflict detection, point
  locking, sequential route release, SPAD detection, occupied-block protection,
  failed-point handling
- Multiple simultaneous throttles, consists-ready train model, manual-first
  operation with direction control and decoder functions F0–F28
- Interactive track plan editor (straight/curve/point/signal/block tools,
  drag-to-move endpoints, snap connection, save/load)
- Remote operation: WebSocket real-time channel, JWT auth, roles
  (viewer/operator/admin), operator control locking, audit event log,
  automatic reconnection with authoritative state resync
- Home Assistant integration over MQTT with discovery (optional, non-blocking)
- Camera panel with per-location stream association (MJPEG/HLS embed points)
- Global and per-train emergency stop, fault injection, stress scenario
- Persistent state: the railway survives restarts (trains resume at stand)

## Quick start (development)

```bash
cd backend
pip install -r requirements-dev.txt
RCC_STATIC_DIR=../frontend/dist python -m uvicorn app.main:app --host 0.0.0.0 --port 8000
```

Open http://localhost:8000 and sign in with **admin / admin123** (change it).

Frontend development with hot reload:

```bash
cd frontend && npm install && npm run dev     # http://localhost:5173 (proxies to :8000)
```

Run the test suite:

```bash
cd backend && python -m pytest tests/ -q
```

## Production deployment (dedicated mini PC)

```bash
RCC_SECRET_KEY=$(openssl rand -hex 32) RCC_ADMIN_PASSWORD=choose-a-strong-password \
  docker compose up -d --build
```

See [docs/DEPLOYMENT.md](docs/DEPLOYMENT.md) for the full installation guide,
[docs/REMOTE_ACCESS.md](docs/REMOTE_ACCESS.md) for Tailscale remote access, and
[docs/MQTT_HOME_ASSISTANT.md](docs/MQTT_HOME_ASSISTANT.md) for Home Assistant.

## Repository layout

```
backend/            FastAPI application
  app/core/         track graph, physics, interlocking, simulation engine
  app/hardware/     command-station abstraction + simulated DCC-EX
  app/api/          REST + WebSocket
  app/auth/         users, JWT, roles
  app/persistence/  SQLite store (users, layouts, locos, snapshots, events)
  app/mqtt_integration/  Home Assistant / MQTT client
  app/demo_layout.py     demonstration railway "Ashford & Millbrook"
  tests/            automated test suite (51 tests)
frontend/           React + TypeScript control desk (Vite)
docs/               architecture, deployment, remote access, MQTT, performance
Dockerfile          all-in-one image (frontend build + backend runtime)
docker-compose.yml  production deployment (+ optional Mosquitto broker)
```

## Documentation

- [Architecture](docs/ARCHITECTURE.md)
- [Deployment & operations](docs/DEPLOYMENT.md)
- [Remote access](docs/REMOTE_ACCESS.md)
- [Home Assistant / MQTT](docs/MQTT_HOME_ASSISTANT.md)
- [Performance & test report](docs/PERFORMANCE.md)
- [Known limitations & roadmap](docs/LIMITATIONS.md)
