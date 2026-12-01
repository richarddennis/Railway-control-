import { useEffect, useState } from "react";
import { api } from "../api";
import { pushLocalEvent } from "../store";
import type { Loco } from "../types";

const EMPTY: Omit<Loco, "id"> = {
  name: "", dcc_address: 3, loco_type: "diesel", max_scale_mph: 75,
  accel_rate: 6, brake_rate: 10, estop_rate: 40, mass_t: 80,
  speed_steps: 128, num_functions: 29, length_mm: 220, momentum: 1,
};

export default function LocosPanel({ locos, onChanged }: { locos: Loco[]; onChanged: () => void }) {
  const [sel, setSel] = useState<Loco | null>(null);
  const [form, setForm] = useState(EMPTY);

  useEffect(() => {
    if (sel) {
      const { id, ...rest } = sel;
      setForm(rest);
    }
  }, [sel?.id]);

  const set = (k: keyof typeof EMPTY, v: string | number) =>
    setForm((f) => ({ ...f, [k]: typeof f[k] === "number" ? Number(v) : v }));

  async function save() {
    if (!sel) return;
    try {
      await api(`/api/locos/${sel.id}`, { method: "PUT", body: JSON.stringify(form) });
      pushLocalEvent("info", `Loco profile saved: ${form.name}`);
      onChanged();
    } catch (e) { pushLocalEvent("warning", (e as Error).message); }
  }

  async function create() {
    const id = `loco-${Date.now().toString(36)}`;
    try {
      await api(`/api/locos/${id}`, { method: "PUT", body: JSON.stringify({ ...EMPTY, name: "New loco" }) });
      onChanged();
    } catch (e) { pushLocalEvent("warning", (e as Error).message); }
  }

  return (
    <div className="admin">
      <section>
        <h3>Locomotive roster</h3>
        <table className="table">
          <thead><tr><th>Name</th><th>Type</th><th>DCC</th><th>Max mph</th><th /></tr></thead>
          <tbody>
            {locos.map((l) => (
              <tr key={l.id} className={sel?.id === l.id ? "row-sel" : ""}>
                <td>{l.name}</td><td>{l.loco_type}</td><td>{l.dcc_address}</td>
                <td>{l.max_scale_mph}</td>
                <td><button onClick={() => setSel(l)}>Edit</button></td>
              </tr>
            ))}
          </tbody>
        </table>
        <button onClick={create}>New locomotive</button>
      </section>
      {sel && (
        <section>
          <h3>Edit: {sel.name}</h3>
          <div className="loco-form">
            {(Object.keys(EMPTY) as (keyof typeof EMPTY)[]).map((k) => (
              <label key={k}>
                <span>{k.replace(/_/g, " ")}</span>
                {k === "loco_type"
                  ? <select value={form[k] as string} onChange={(e) => set(k, e.target.value)}>
                      <option value="steam">steam</option><option value="diesel">diesel</option>
                      <option value="electric">electric</option>
                    </select>
                  : typeof form[k] === "number"
                    ? <input type="number" step="any" value={form[k] as number}
                             onChange={(e) => set(k, e.target.value)} />
                    : <input type="text" value={form[k] as string}
                             onChange={(e) => set(k, e.target.value)} />}
              </label>
            ))}
          </div>
          <button className="primary" onClick={save}>Save profile</button>
        </section>
      )}
    </div>
  );
}
