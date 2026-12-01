// Central client state: reconnecting WebSocket + tiny external store.
import { useSyncExternalStore } from "react";
import type { EventItem, Layout, LiveState, Loco } from "./types";
import { getToken } from "./api";

export interface ClientState {
  connected: boolean;
  layout: Layout | null;
  locos: Loco[];
  live: LiveState | null;
  events: EventItem[];
  you: { username: string; role: string } | null;
}

let state: ClientState = {
  connected: false, layout: null, locos: [], live: null, events: [], you: null,
};
const listeners = new Set<() => void>();

function setState(patch: Partial<ClientState>) {
  state = { ...state, ...patch };
  listeners.forEach((l) => l());
}

export function useClientState(): ClientState {
  return useSyncExternalStore(
    (cb) => { listeners.add(cb); return () => listeners.delete(cb); },
    () => state,
  );
}

export function pushLocalEvent(level: string, message: string) {
  const ev: EventItem = { id: Math.random().toString(36).slice(2), ts: Date.now() / 1000, level, source: "ui", message, context: {} };
  setState({ events: [...state.events.slice(-499), ev] });
}

export function setLocos(locos: Loco[]) { setState({ locos }); }

// ---------------------------------------------------------------------------
let ws: WebSocket | null = null;
let reconnectDelay = 500;
let started = false;

export function connect() {
  if (started) return;
  started = true;
  open();
}

function open() {
  const token = getToken();
  if (!token) { started = false; return; }
  const proto = location.protocol === "https:" ? "wss" : "ws";
  ws = new WebSocket(`${proto}://${location.host}/ws?token=${encodeURIComponent(token)}`);

  ws.onopen = () => { reconnectDelay = 500; setState({ connected: true }); };
  ws.onclose = () => {
    setState({ connected: false });
    setTimeout(open, reconnectDelay);
    reconnectDelay = Math.min(reconnectDelay * 1.7, 8000);
  };
  ws.onerror = () => ws?.close();
  ws.onmessage = (e) => {
    let msg: any;
    try { msg = JSON.parse(e.data); } catch { return; }
    if (msg.type === "snapshot") {
      setState({
        layout: msg.layout, locos: msg.locos, live: msg.state,
        you: msg.you, events: msg.events ?? [],
      });
    } else if (msg.type === "state") {
      setState({ live: msg.state });
    } else if (msg.type === "event") {
      setState({ events: [...state.events.slice(-499), msg.event] });
    } else if (msg.type === "ack" && !msg.ok) {
      pushLocalEvent("warning", `Command rejected: ${msg.error ?? msg.action}`);
    }
  };
}

export function sendAction(action: Record<string, unknown>) {
  if (ws && ws.readyState === WebSocket.OPEN) {
    ws.send(JSON.stringify(action));
    return true;
  }
  pushLocalEvent("warning", "Not connected — command not sent");
  return false;
}
