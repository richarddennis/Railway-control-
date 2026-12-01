# Remote access — operate from anywhere

The platform is designed for a private-network overlay: the mini PC is **never**
exposed to the public internet directly. Tailscale (WireGuard-based) gives every
operator end-to-end encrypted access from any device with zero router/firewall
configuration.

## Setup

1. **On the mini PC:**

   ```bash
   curl -fsSL https://tailscale.com/install.sh | sh
   sudo tailscale up
   tailscale ip -4        # note the 100.x.y.z address
   ```

2. **On each operator device** (desktop, laptop, tablet, phone): install
   Tailscale, sign in to the same tailnet.

3. **Operate:** open `http://100.x.y.z:8000` in the browser. The full control
   desk — track diagram, throttles, routes, editor, cameras — works over this
   connection. WebSocket live updates use the same encrypted channel.

## Hardening checklist

- Set `RCC_SECRET_KEY` to a long random value (JWT signing).
- Change the bootstrap admin password; create per-person accounts with the
  lowest sufficient role (viewer / operator / admin).
- Use Tailscale ACLs to restrict which devices can reach the mini PC.
- Do **not** forward port 8000 on your router; do not expose MQTT (1883) or any
  future DCC-EX serial/TCP interface to the internet.
- For HTTPS-in-the-browser warnings avoidance, Tailscale serves fine over HTTP
  inside the tailnet (WireGuard already encrypts). If you terminate TLS anyway
  (e.g. Caddy with `tailscale cert`), the app needs no changes — WebSocket
  upgrades ride the same connection.

## Behaviour on disconnect

- The railway server keeps running; the simulation never depends on a client.
- With `RCC_DISCONNECT_POLICY=keep` (default), trains continue as set.
  With `stop`, trains locked by the disconnected operator are emergency-stopped.
- On reconnect, the client receives the complete authoritative state
  (layout snapshot + live train/point/signal/block state), so a browser refresh
  or roaming between networks is seamless.

## Operator control locking

Only one operator drives a given train at a time: touching a throttle acquires
the lock; others see the train as locked. Admins can force-release. All logins,
logouts and control conflicts are recorded in the audit event log.
