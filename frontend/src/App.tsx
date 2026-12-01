import { useEffect, useState } from "react";
import { api, getToken, login, logout } from "./api";
import { connect, pushLocalEvent, sendAction, setLocos, useClientState } from "./store";
import TrackCanvas, { EditorTool } from "./components/TrackCanvas";
import ThrottlePanel from "./components/ThrottlePanel";
import RoutesPanel from "./components/RoutesPanel";
import EventLog from "./components/EventLog";
import AdminPanel from "./components/AdminPanel";
import CamerasPanel from "./components/CamerasPanel";
import LocosPanel from "./components/LocosPanel";
import type { Layout, Loco } from "./types";

type Tab = "desk" | "editor" | "locos" | "cameras" | "admin";

export default function App() {
  const [authed, setAuthed] = useState(!!getToken());
  const s = useClientState();

  useEffect(() => { if (authed) connect(); }, [authed]);

  if (!authed) return <Login onOk={() => setAuthed(true)} />;
  if (!s.layout) return <div className="loading">Connecting to railway…</div>;

  return <Shell onLogout={() => { logout(); location.reload(); }} />;
}

function Login({ onOk }: { onOk: () => void }) {
  const [u, setU] = useState("");
  const [p, setP] = useState("");
  const [err, setErr] = useState("");
  async function submit(e: React.FormEvent) {
    e.preventDefault();
    try { await login(u, p); onOk(); }
    catch { setErr("Invalid username or password"); }
  }
  return (
    <div className="login-wrap">
      <form className="login" onSubmit={submit}>
        <h1>Railway Control Centre</h1>
        <input autoFocus placeholder="Username" value={u} onChange={(e) => setU(e.target.value)} />
        <input type="password" placeholder="Password" value={p} onChange={(e) => setP(e.target.value)} />
        {err && <div className="error-box">{err}</div>}
        <button className="primary" type="submit">Sign in</button>
        <p className="muted small">Default: admin / admin123 — change it after first login.</p>
      </form>
    </div>
  );
}

function Shell({ onLogout }: { onLogout: () => void }) {
  const s = useClientState();
  const [tab, setTab] = useState<Tab>("desk");
  const [selected, setSelected] = useState<string | null>(null);
  const [editor, setEditor] = useState<EditorTool>({ tool: "select", blockId: "" });
  const [draft, setDraft] = useState<Layout | null>(null);
  const canEdit = s.you?.role === "admin";
  const canDrive = s.you?.role === "operator" || s.you?.role === "admin";

  const layout = tab === "editor" && draft ? draft : s.layout!;
  const estop = s.live?.global_estop;

  async function saveLayout() {
    if (!draft) return;
    try {
      await api("/api/layout", { method: "PUT", body: JSON.stringify(draft) });
      pushLocalEvent("info", `Layout '${draft.name}' saved`);
      setDraft(null);
    } catch (e) { pushLocalEvent("warning", `Save failed: ${(e as Error).message}`); }
  }

  return (
    <div className="shell">
      <header className="topbar">
        <span className="brand">RCC</span>
        <span className="layout-name">{s.layout!.name}</span>
        <nav>
          {(["desk", "editor", "locos", "cameras", "admin"] as Tab[]).map((t) => (
            <button key={t} className={tab === t ? "tab active" : "tab"}
              onClick={() => setTab(t)}>
              {t[0].toUpperCase() + t.slice(1)}
            </button>
          ))}
        </nav>
        <span className={`conn ${s.connected ? "ok" : "bad"}`}>
          {s.connected ? "● live" : "○ reconnecting"}
        </span>
        <span className="muted small">{s.you?.username} ({s.you?.role})</span>
        <button
          className={estop ? "estop-btn active" : "estop-btn"}
          disabled={!canDrive}
          onClick={() => sendAction({ action: estop ? "estop_reset" : "estop" })}>
          {estop ? "RESET E-STOP" : "EMERGENCY STOP"}
        </button>
        <button onClick={onLogout}>Log out</button>
      </header>

      {estop && <div className="estop-banner">EMERGENCY STOP ACTIVE — all trains braking</div>}

      {tab === "desk" && (
        <div className="desk">
          <div className="canvas-wrap">
            <TrackCanvas
              layout={layout} live={s.live} mode="operate"
              onThrowPoint={(id, pos) => sendAction({ action: "point", point_id: id, position: pos })}
              onSelectElement={(sel) => setSelected(sel)}
            />
          </div>
          <aside className="sidebar">
            <section>
              <h3>Throttles</h3>
              <ThrottlePanel live={s.live} locos={s.locos} you={s.you} />
            </section>
            <section>
              <h3>Routes {selected?.startsWith("signal:") ? `(${selected.slice(7)})` : ""}</h3>
              <RoutesPanel live={s.live}
                selectedSignal={selected?.startsWith("signal:") ? selected.slice(7) : null} />
            </section>
            <section className="grow">
              <h3>Events</h3>
              <EventLog events={s.events} />
            </section>
          </aside>
        </div>
      )}

      {tab === "editor" && (
        canEdit ? (
          <div className="desk">
            <div className="canvas-wrap">
              <TrackCanvas
                layout={layout} live={s.live} mode="edit" editor={editor}
                onEditLayout={(l) => setDraft(l)}
                onSelectElement={setSelected}
                selectedId={selected}
              />
            </div>
            <aside className="sidebar">
              <section>
                <h3>Editor tools</h3>
                <div className="tool-grid">
                  {(["select", "straight", "curve", "point", "signal", "block", "delete"] as const).map((t) => (
                    <button key={t} className={editor.tool === t ? "primary" : ""}
                      onClick={() => setEditor({ ...editor, tool: t })}>{t}</button>
                  ))}
                </div>
                {editor.tool === "block" && (
                  <label className="block-assign">
                    Block ID
                    <input value={editor.blockId}
                      onChange={(e) => setEditor({ ...editor, blockId: e.target.value })}
                      placeholder="e.g. B12" />
                  </label>
                )}
                <p className="muted small">
                  Straight/curve: drag between points. Point: click heel, then normal, then
                  diverging end. Signal: click near a track end. Select: drag endpoints to
                  move them. Endpoints snap to neighbours to connect.
                </p>
                <div>
                  <button className="primary" onClick={saveLayout} disabled={!draft}>Save layout</button>{" "}
                  <button onClick={() => setDraft(null)} disabled={!draft}>Discard changes</button>
                </div>
              </section>
              <section className="grow">
                <h3>Element</h3>
                <ElementInspector layout={layout} selected={selected}
                  onChange={(l) => setDraft(l)} />
              </section>
            </aside>
          </div>
        ) : <div className="panel-empty">Layout editing requires the admin role.</div>
      )}

      {tab === "locos" && <LocosPanel locos={s.locos} onChanged={async () => {
        setLocos(await api<Loco[]>("/api/locos"));
      }} />}

      {tab === "cameras" && <CamerasPanel layout={s.layout!} canEdit={canDrive} />}

      {tab === "admin" && (canEdit ? <AdminPanel /> :
        <div className="panel-empty">Administration requires the admin role.</div>)}
    </div>
  );
}

function ElementInspector({ layout, selected, onChange }:
  { layout: Layout; selected: string | null; onChange: (l: Layout) => void }) {
  if (!selected?.startsWith("element:"))
    return <div className="panel-empty">Click an element with the select tool.</div>;
  const id = selected.slice(8);
  const seg = layout.segments.find((x) => x.id === id);
  const t = layout.turnouts.find((x) => x.id === id);
  const el: any = seg ?? t;
  if (!el) return <div className="panel-empty">Unknown element {id}</div>;

  const set = (k: string, v: unknown) => {
    const l = structuredClone(layout);
    const target: any = l.segments.find((x) => x.id === id) ?? l.turnouts.find((x) => x.id === id);
    target[k] = v === "" ? (k === "block_id" ? null : v) : v;
    onChange(l);
  };

  return (
    <div className="loco-form">
      <div className="muted small">{seg ? "Track segment" : "Point"} · {id}</div>
      <label><span>name</span>
        <input value={el.name ?? ""} onChange={(e) => set("name", e.target.value)} /></label>
      <label><span>block</span>
        <input value={el.block_id ?? ""} onChange={(e) => set("block_id", e.target.value)} /></label>
      {seg && <>
        <label><span>gradient ‰</span>
          <input type="number" step="any" value={el.gradient}
            onChange={(e) => set("gradient", Number(e.target.value))} /></label>
        <label><span>kind</span>
          <select value={el.kind} onChange={(e) => set("kind", e.target.value)}>
            <option value="track">track</option><option value="station">station</option>
            <option value="siding">siding</option>
          </select></label>
        <label><span>platform</span>
          <input value={el.platform ?? ""} onChange={(e) => set("platform", e.target.value)} /></label>
      </>}
      {t && <label><span>DCC accessory address</span>
        <input type="number" value={el.accessory_address}
          onChange={(e) => set("accessory_address", Number(e.target.value))} /></label>}
    </div>
  );
}
