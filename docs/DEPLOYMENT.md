# Deployment guide — dedicated mini PC

Target: an always-on mini PC (Intel N100 or similar is ample; see
docs/PERFORMANCE.md) at the railway location, running Docker.

## Prerequisites

- Linux (Debian/Ubuntu recommended), Docker Engine + Compose plugin
- 2 GB RAM, 10 GB disk
- Tailscale (recommended) for remote access — see docs/REMOTE_ACCESS.md

## Installation

```bash
git clone <your repo> railway-control-centre
cd railway-control-centre

# required production secrets
export RCC_SECRET_KEY=$(openssl rand -hex 32)
export RCC_ADMIN_PASSWORD='choose-a-strong-password'

docker compose up -d --build
```

The control desk is now on `http://<mini-pc>:8000`. Sign in as `admin` with the
password above and create individual operator accounts (Admin tab).

To persist secrets across shells, write them to a `.env` file next to
`docker-compose.yml` (Compose reads it automatically):

```
RCC_SECRET_KEY=...
RCC_ADMIN_PASSWORD=...
```

## Configuration reference

| Variable | Default | Purpose |
|---|---|---|
| `RCC_SECRET_KEY` | dev value | JWT signing key — **must be set in production** |
| `RCC_ADMIN_PASSWORD` | `admin123` | bootstrap admin password (first start only) |
| `RCC_PORT` | `8000` | HTTP/WS port |
| `RCC_SIM_TICK_HZ` | `20` | simulation tick rate |
| `RCC_BROADCAST_HZ` | `10` | WebSocket state broadcast rate |
| `RCC_DISCONNECT_POLICY` | `keep` | `keep` trains running or `stop` them when an operator disconnects |
| `RCC_SNAPSHOT_INTERVAL_S` | `5` | state snapshot cadence |
| `RCC_MQTT_ENABLED` | `false` | enable Home Assistant integration |
| `RCC_MQTT_HOST` etc. | — | broker connection, see docs/MQTT_HOME_ASSISTANT.md |

## Start / stop / update

```bash
docker compose up -d          # start
docker compose down           # stop (state snapshot saved automatically)
docker compose logs -f railway
docker compose up -d --build  # update after git pull
```

`restart: unless-stopped` brings the railway back automatically after a power
cut or crash. On startup the previous operating state is restored with all
trains at stand.

## Backup and restore

All persistent data lives in the `railway-data` volume:

```bash
# backup
docker run --rm -v railway-control-centre_railway-data:/data -v "$PWD":/backup \
  alpine tar czf /backup/rcc-backup-$(date +%F).tar.gz -C /data .

# restore
docker run --rm -v railway-control-centre_railway-data:/data -v "$PWD":/backup \
  alpine tar xzf /backup/rcc-backup-YYYY-MM-DD.tar.gz -C /data
```

## Home Assistant

See docs/MQTT_HOME_ASSISTANT.md. Quick path:

```bash
RCC_MQTT_ENABLED=true RCC_MQTT_HOST=<broker> docker compose --profile mqtt up -d
```

## Troubleshooting

| Symptom | Check |
|---|---|
| Cannot reach the desk remotely | `tailscale status` on both devices; firewall allows 8000 on the tailnet |
| Login fails | admin password only applies on first start; recreate the volume or add a new admin via an existing admin |
| Trains don't move | is E-STOP active? is the block ahead occupied? check the event log |
| Point won't move | locked by an active route, block occupied, or point failed (Admin → fault injection) |
| MQTT offline | railway keeps working; check broker address/credentials; the client retries every 15 s |
| High CPU | lower `RCC_SIM_TICK_HZ` to 10; see performance report |
