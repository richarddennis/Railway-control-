import { useEffect, useState } from "react";
import { api, post } from "../api";
import type { LiveState, RouteInfo } from "../types";

export default function RoutesPanel({ live, selectedSignal }:
  { live: LiveState | null; selectedSignal: string | null }) {
  const [routes, setRoutes] = useState<RouteInfo[]>([]);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    const load = () => api<RouteInfo[]>("/api/routes").then(setRoutes).catch(() => {});
    load();
    const t = setInterval(load, 3000);
    return () => clearInterval(t);
  }, []);

  const shown = selectedSignal
    ? routes.filter((r) => r.entry_signal_id === selectedSignal)
    : routes;

  async function setRoute(id: string) {
    setError(null);
    try { await post("/api/routes/set", { route_id: id }); }
    catch (e) { setError((e as Error).message); }
    setRoutes(await api<RouteInfo[]>("/api/routes"));
  }
  async function release(id: string) {
    setError(null);
    try { await post(`/api/routes/${id}/release`); }
    catch (e) { setError((e as Error).message); }
    setRoutes(await api<RouteInfo[]>("/api/routes"));
  }

  return (
    <div>
      {selectedSignal && (
        <div className="muted small">Routes from {selectedSignal}</div>
      )}
      {error && <div className="error-box">{error}</div>}
      <div className="route-list">
        {shown.map((r) => (
          <div key={r.id} className={`route ${r.active ? "active" : ""}`}>
            <div>
              <strong>{r.name || r.id}</strong>
              <div className="muted small">{r.blocks.join(" → ")}</div>
            </div>
            {r.active
              ? <button onClick={() => release(r.id)}>Release</button>
              : <button className="primary" onClick={() => setRoute(r.id)}>Set</button>}
          </div>
        ))}
        {!shown.length && <div className="panel-empty">No routes defined.</div>}
      </div>
      <div className="muted small" style={{ marginTop: 8 }}>
        Live signal aspects: {Object.entries(live?.signals ?? {}).map(([k, v]) => `${k}:${v}`).join("  ")}
      </div>
    </div>
  );
}
