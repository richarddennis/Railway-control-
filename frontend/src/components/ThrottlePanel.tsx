import type { LiveState, Loco } from "../types";
import { sendAction } from "../store";

const STEPS = 126;

export default function ThrottlePanel({ live, locos, you }:
  { live: LiveState | null; locos: Loco[]; you: { role: string } | null }) {
  const canDrive = you?.role === "operator" || you?.role === "admin";
  const trains = live?.trains ?? [];

  if (!trains.length) return <div className="panel-empty">No trains on the railway.</div>;

  return (
    <div className="throttle-list">
      {trains.map((t) => {
        const loco = locos.find((l) => l.id === t.loco_ids[0]);
        const lockedOut = !!t.locked_by && t.locked_by !== youUsername(you);
        return (
          <div key={t.id} className={`throttle ${t.estop ? "estop" : ""}`}>
            <div className="throttle-head">
              <strong>{t.name}</strong>
              <span className="muted">{loco?.name}</span>
              <span className={`pill ${t.estop ? "pill-red" : ""}`}>
                {t.estop ? "ESTOP" : `${t.scale_mph.toFixed(0)} mph`}
              </span>
            </div>
            <div className="throttle-sub muted">
              {t.block ?? "—"} · step {t.throttle_step} · {t.direction > 0 ? "fwd" : "rev"}
              {t.locked_by ? ` · locked by ${t.locked_by}` : ""}
            </div>
            <input
              type="range" min={0} max={STEPS} value={t.throttle_step}
              disabled={!canDrive || lockedOut}
              onChange={(e) => sendAction({ action: "throttle", train_id: t.id, step: Number(e.target.value) })}
            />
            <div className="throttle-btns">
              <button disabled={!canDrive || lockedOut}
                onClick={() => sendAction({ action: "throttle", train_id: t.id, step: t.throttle_step, direction: -t.direction })}>
                ⇄ Reverse
              </button>
              <button disabled={!canDrive || lockedOut}
                onClick={() => sendAction({ action: "throttle", train_id: t.id, step: 0 })}>
                Stop
              </button>
              <button
                disabled={!canDrive || lockedOut}
                className={t.functions["0"] ? "on" : ""}
                onClick={() => sendAction({ action: "function", train_id: t.id, function: 0, on: !t.functions["0"] })}>
                F0 Lights
              </button>
              <button
                disabled={!canDrive || lockedOut}
                className={t.functions["1"] ? "on" : ""}
                onClick={() => sendAction({ action: "function", train_id: t.id, function: 1, on: !t.functions["1"] })}>
                F1
              </button>
              <button className="danger" disabled={!canDrive}
                onClick={() => sendAction({ action: "estop_train", train_id: t.id })}>
                E-STOP
              </button>
            </div>
          </div>
        );
      })}
    </div>
  );
}

function youUsername(you: { role: string } | null) {
  return (you as { username?: string } | null)?.username;
}
