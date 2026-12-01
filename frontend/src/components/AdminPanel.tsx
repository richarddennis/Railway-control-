import { useEffect, useState } from "react";
import { api } from "../api";
import { pushLocalEvent } from "../store";

interface User { username: string; role: string; created_at: number }

export default function AdminPanel() {
  const [users, setUsers] = useState<User[]>([]);
  const [metrics, setMetrics] = useState<Record<string, any> | null>(null);
  const [name, setName] = useState("");
  const [pass, setPass] = useState("");
  const [role, setRole] = useState("viewer");

  async function load() {
    try {
      setUsers(await api<User[]>("/api/users"));
      setMetrics(await api("/api/metrics"));
    } catch { /* not admin */ }
  }
  useEffect(() => { load(); }, []);

  async function addUser() {
    try {
      await api("/api/users", { method: "POST", body: JSON.stringify({ username: name, password: pass, role }) });
      setName(""); setPass("");
      load();
    } catch (e) { pushLocalEvent("warning", (e as Error).message); }
  }
  async function delUser(u: string) {
    try { await api(`/api/users/${u}`, { method: "DELETE" }); load(); }
    catch (e) { pushLocalEvent("warning", (e as Error).message); }
  }

  return (
    <div className="admin">
      <section>
        <h3>Users</h3>
        <table className="table">
          <thead><tr><th>User</th><th>Role</th><th /></tr></thead>
          <tbody>
            {users.map((u) => (
              <tr key={u.username}>
                <td>{u.username}</td><td>{u.role}</td>
                <td><button onClick={() => delUser(u.username)}>Delete</button></td>
              </tr>
            ))}
          </tbody>
        </table>
        <div className="camera-form">
          <input placeholder="username" value={name} onChange={(e) => setName(e.target.value)} />
          <input placeholder="password" type="password" value={pass} onChange={(e) => setPass(e.target.value)} />
          <select value={role} onChange={(e) => setRole(e.target.value)}>
            <option value="viewer">viewer</option>
            <option value="operator">operator</option>
            <option value="admin">admin</option>
          </select>
          <button className="primary" onClick={addUser}>Add user</button>
        </div>
      </section>
      <section>
        <h3>System metrics</h3>
        {metrics && (
          <pre className="metrics">{JSON.stringify(metrics, null, 2)}</pre>
        )}
        <button onClick={load}>Refresh</button>{" "}
        <button onClick={async () => { await api("/api/scenarios/stress?trains=8", { method: "POST" }); pushLocalEvent("info", "Stress scenario started"); }}>
          Run stress scenario
        </button>
      </section>
    </div>
  );
}
