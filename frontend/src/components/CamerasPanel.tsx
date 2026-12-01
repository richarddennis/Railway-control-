import { useState } from "react";
import { api, post } from "../api";
import { pushLocalEvent } from "../store";
import type { Camera, Layout } from "../types";

export default function CamerasPanel({ layout, canEdit }:
  { layout: Layout; canEdit: boolean }) {
  const [cams, setCams] = useState<Camera[]>(layout.cameras ?? []);
  const [name, setName] = useState("");
  const [url, setUrl] = useState("");

  async function addCam() {
    if (!name.trim()) return;
    const cam: Camera = {
      id: `cam-${Date.now().toString(36)}`, name: name.trim(), url: url.trim(),
      location: {},
    };
    try {
      await api(`/api/cameras/${cam.id}`, { method: "PUT", body: JSON.stringify(cam) });
      setCams([...cams.filter((c) => c.id !== cam.id), cam]);
      setName(""); setUrl("");
      pushLocalEvent("info", `Camera '${cam.name}' saved`);
    } catch (e) {
      pushLocalEvent("warning", `Camera save failed: ${(e as Error).message}`);
    }
  }

  return (
    <div>
      <p className="muted small">
        Camera feeds are integration points: enter an MJPEG/HLS image URL reachable
        from this browser (e.g. a camera proxy on the railway LAN). The simulator
        does not require cameras.
      </p>
      <div className="camera-grid">
        {cams.map((c) => (
          <div key={c.id} className="camera-card">
            <div className="camera-title">{c.name}</div>
            {c.url
              ? <img src={c.url} alt={c.name} className="camera-feed"
                     onError={(e) => ((e.target as HTMLImageElement).style.display = "none")} />
              : <div className="camera-feed camera-off">No stream configured</div>}
          </div>
        ))}
        {!cams.length && <div className="panel-empty">No cameras configured.</div>}
      </div>
      {canEdit && (
        <div className="camera-form">
          <input placeholder="Camera name" value={name} onChange={(e) => setName(e.target.value)} />
          <input placeholder="Stream URL (MJPEG/HLS img endpoint)" value={url} onChange={(e) => setUrl(e.target.value)} />
          <button className="primary" onClick={addCam}>Add camera</button>
        </div>
      )}
    </div>
  );
}
