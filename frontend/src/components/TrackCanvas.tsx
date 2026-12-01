import { useEffect, useMemo, useRef, useState } from "react";
import type { Layout, LiveState, Segment, Turnout } from "../types";

// ---------------------------------------------------------------------------
// View transform

export interface View { cx: number; cy: number; scale: number }

const SNAP = 10;

export function snap(v: number) { return Math.round(v / SNAP) * SNAP; }

function segPoints(s: Segment): [number, number][] {
  return [[s.ax, s.ay], ...(s.via ?? []), [s.bx, s.by]];
}

export function turnoutLines(t: Turnout): { normal: [number, number][]; reverse: [number, number][] } {
  return {
    normal: [[t.hx, t.hy], [t.nx, t.ny]],
    reverse: [[t.hx, t.hy], [(t.hx + t.rx) / 2, (t.hy + t.ry) / 2], [t.rx, t.ry]],
  };
}

// ---------------------------------------------------------------------------

export interface EditorTool {
  tool: "select" | "straight" | "curve" | "point" | "signal" | "block" | "delete";
  blockId: string;
}

interface Props {
  layout: Layout;
  live: LiveState | null;
  mode: "operate" | "edit";
  editor?: EditorTool;
  onEditLayout?: (l: Layout) => void;
  onThrowPoint?: (id: string, pos: string) => void;
  onSelectElement?: (desc: string | null) => void;
  selectedId?: string | null;
  followTrainId?: string | null;
}

const ASPECT_COLOR: Record<string, string> = {
  red: "#e5484d", yellow: "#f5c518", double_yellow: "#f5c518", green: "#46c96b",
};

export default function TrackCanvas(props: Props) {
  const { layout, live, mode } = props;
  const canvasRef = useRef<HTMLCanvasElement>(null);
  const [view, setView] = useState<View | null>(null);
  const dragRef = useRef<{
    kind: "pan" | "new-seg" | "new-curve" | "new-point" | "endpoint" | null;
    startX: number; startY: number; lastX: number; lastY: number;
    pending?: Partial<Segment & Turnout>; pointClicks?: [number, number][];
    endpoint?: { elId: string; field: string };
  }>({ kind: null, startX: 0, startY: 0, lastX: 0, lastY: 0 });
  const [ghost, setGhost] = useState<[number, number][] | null>(null);
  const [, force] = useState(0);

  // fit view on layout change
  useEffect(() => {
    const b = layoutBounds(layout);
    const c = canvasRef.current;
    if (!b || !c) return;
    const scale = Math.min(c.clientWidth / (b.w + 300), c.clientHeight / (b.h + 300));
    setView({ cx: b.cx, cy: b.cy, scale: Math.max(scale, 0.05) });
  }, [layout.name]);

  const occupancy = live?.occupancy_all ?? {};
  const reservedBlocks = useMemo(() => {
    const set = new Set<string>();
    if (live) for (const r of Object.values(live.routes)) if (r.active) {
      const route = layout.routes.find((x) => x.id === Object.keys(live.routes).find((k) => live.routes[k] === r));
      route?.blocks.forEach((b) => set.add(b));
    }
    return set;
  }, [live, layout]);

  // redraw on rAF when inputs change
  useEffect(() => {
    let raf = 0;
    const draw = () => {
      raf = 0;
      const canvas = canvasRef.current;
      if (!canvas || !view) return;
      render(canvas, view, props, occupancy, reservedBlocks, ghost);
    };
    if (!raf) raf = requestAnimationFrame(draw);
    return () => { if (raf) cancelAnimationFrame(raf); };
  });

  function toWorld(e: React.MouseEvent): [number, number] {
    const c = canvasRef.current!;
    const r = c.getBoundingClientRect();
    return [(e.clientX - r.left - r.width / 2) / view!.scale + view!.cx,
            (e.clientY - r.top - r.height / 2) / view!.scale + view!.cy];
  }

  function onWheel(e: React.WheelEvent) {
    if (!view) return;
    const f = e.deltaY < 0 ? 1.15 : 1 / 1.15;
    setView({ ...view, scale: Math.min(3, Math.max(0.03, view.scale * f)) });
  }

  function onMouseDown(e: React.MouseEvent) {
    if (!view) return;
    const [wx, wy] = toWorld(e);
    dragRef.current = { kind: "pan", startX: wx, startY: wy, lastX: wx, lastY: wy };

    if (mode === "edit" && props.editor && props.onEditLayout) {
      const tool = props.editor.tool;
      if (tool === "straight" || tool === "curve") {
        const [sx, sy] = snapToPort(layout, snap(wx), snap(wy));
        dragRef.current.kind = tool === "straight" ? "new-seg" : "new-curve";
        dragRef.current.startX = sx; dragRef.current.startY = sy;
        setGhost([[sx, sy], [sx, sy]]);
        return;
      }
      if (tool === "point") {
        dragRef.current.kind = "new-point";
        dragRef.current.pointClicks = [[snap(wx), snap(wy)]];
        setGhost([[snap(wx), snap(wy)]]);
        return;
      }
    }
  }

  function onMouseMove(e: React.MouseEvent) {
    if (!view) return;
    const [wx, wy] = toWorld(e);
    const d = dragRef.current;
    if (d.kind === "pan" && e.buttons === 1) {
      setView({ ...view, cx: view.cx - (wx - d.startX), cy: view.cy - (wy - d.startY) });
      return;
    }
    if ((d.kind === "new-seg" || d.kind === "new-curve") && ghost) {
      setGhost([ghost[0], [snap(wx), snap(wy)]]);
    } else if (d.kind === "endpoint" && d.endpoint && props.onEditLayout) {
      const l = structuredClone(layout);
      const [nx, ny] = snapToPort(l, snap(wx), snap(wy), d.endpoint.elId);
      const seg = l.segments.find((s) => s.id === d.endpoint!.elId);
      if (seg) {
        if (d.endpoint.field === "a") { seg.ax = nx; seg.ay = ny; }
        else if (d.endpoint.field === "b") { seg.bx = nx; seg.by = ny; }
        else if (d.endpoint.field.startsWith("via")) {
          seg.via[Number(d.endpoint.field.slice(3))] = [nx, ny];
        }
        seg.length_mm = 0; // recompute
        props.onEditLayout(recompute(l));
        force((x) => x + 1);
      }
      const t = l.turnouts.find((t) => t.id === d.endpoint!.elId);
      if (t) {
        if (d.endpoint.field === "heel") { t.hx = nx; t.hy = ny; }
        if (d.endpoint.field === "normal") { t.nx = nx; t.ny = ny; }
        if (d.endpoint.field === "reverse") { t.rx = nx; t.ry = ny; }
        props.onEditLayout(recompute(l));
        force((x) => x + 1);
      }
    }
  }

  function onMouseUp(e: React.MouseEvent) {
    const d = dragRef.current;
    if (!view) return;
    const [wx, wy] = toWorld(e);
    if (d.kind === "new-seg" || d.kind === "new-curve") {
      const [ex, ey] = snapToPort(layout, snap(wx), snap(wy));
      const [sx, sy] = [d.startX, d.startY];
      if (Math.hypot(ex - sx, ey - sy) > 20 && props.onEditLayout) {
        const l = structuredClone(layout);
        const id = nextId(l, "S");
        const via: [number, number][] = [];
        if (d.kind === "new-curve") {
          // quadratic arc bowing perpendicular to the chord
          const mx = (sx + ex) / 2, my = (sy + ey) / 2;
          const dx = ex - sx, dy = ey - sy;
          const len = Math.hypot(dx, dy) || 1;
          const off = len * 0.25;
          const cxp = mx - (dy / len) * off, cyp = my + (dx / len) * off;
          for (let i = 1; i < 8; i++) {
            const t = i / 8;
            const x = (1 - t) * (1 - t) * sx + 2 * (1 - t) * t * cxp + t * t * ex;
            const y = (1 - t) * (1 - t) * sy + 2 * (1 - t) * t * cyp + t * t * ey;
            via.push([snap(x), snap(y)]);
          }
        }
        l.segments.push({
          id, name: "", ax: sx, ay: sy, bx: ex, by: ey, via,
          length_mm: 0, block_id: null, gradient: 0, kind: "track",
          platform: "", element: "segment",
        });
        props.onEditLayout(recompute(l));
      }
      setGhost(null);
    }
    dragRef.current.kind = null;
  }

  function onClick(e: React.MouseEvent) {
    if (!view) return;
    const [wx, wy] = toWorld(e);
    const d = dragRef.current;
    if (Math.hypot(wx - d.startX, wy - d.startY) > 15) return; // it was a drag

    if (mode === "operate") {
      const t = layout.turnouts.find((t) => distToTurnout(t, wx, wy) < 60);
      if (t && props.onThrowPoint) {
        props.onThrowPoint(t.id, t.position === "normal" ? "reverse" : "normal");
        return;
      }
      const sig = layout.signals.find((s) => Math.hypot(s.x - wx, s.y - wy) < 80);
      if (sig && props.onSelectElement) { props.onSelectElement(`signal:${sig.id}`); return; }
      props.onSelectElement?.(null);
      return;
    }

    // edit mode
    const tool = props.editor?.tool;
    if (!tool || !props.onEditLayout) return;
    const l = structuredClone(layout);

    if (tool === "point") {
      const clicks = [...(dragRef.current.pointClicks ?? [])];
      // first click recorded on mousedown; record subsequent clicks here
      if (clicks.length === 0 || Math.hypot(
        wx - clicks[clicks.length - 1][0], wy - clicks[clicks.length - 1][1]) > 5) {
        clicks.push([snap(wx), snap(wy)]);
      }
      dragRef.current.pointClicks = clicks;
      setGhost(clicks.map((c) => [c[0], c[1]] as [number, number]));
      if (clicks.length >= 3) {
        const [[hx, hy], [nx, ny], [rx, ry]] = clicks.map(
          ([x, y]) => snapToPort(l, x, y));
        const id = nextId(l, "P");
        l.turnouts.push({
          id, name: "", hx, hy, nx, ny, rx, ry, position: "normal",
          length_normal_mm: Math.hypot(nx - hx, ny - hy),
          length_reverse_mm: Math.hypot(rx - hx, ry - hy),
          block_id: null, failed: false, locked_by: null,
          accessory_address: 100 + l.turnouts.length, element: "turnout",
        });
        dragRef.current.pointClicks = [];
        setGhost(null);
        props.onEditLayout(recompute(l));
      }
      return;
    }

    if (tool === "signal") {
      const hit = nearestPort(l, wx, wy, 120);
      if (hit) {
        const id = nextId(l, "SIG");
        const [x, y] = portCoord(l, hit.elId, hit.port);
        l.signals.push({ id, name: "", element_id: hit.elId, port: hit.port, aspect: "red", x, y });
        props.onEditLayout(l);
      }
      return;
    }

    if (tool === "block") {
      const hit = nearestElement(l, wx, wy, 80);
      if (hit) {
        const el = l.segments.find((s) => s.id === hit) ?? l.turnouts.find((t) => t.id === hit);
        if (el) {
          el.block_id = props.editor!.blockId || null;
          props.onEditLayout(l);
        }
      }
      return;
    }

    if (tool === "delete") {
      const hit = nearestElement(l, wx, wy, 80);
      const sig = layout.signals.find((s) => Math.hypot(s.x - wx, s.y - wy) < 80);
      if (sig) {
        l.signals = l.signals.filter((s) => s.id !== sig.id);
        props.onEditLayout(l);
        return;
      }
      if (hit) {
        l.segments = l.segments.filter((s) => s.id !== hit);
        l.turnouts = l.turnouts.filter((t) => t.id !== hit);
        props.onEditLayout(l);
      }
      return;
    }

    if (tool === "select") {
      // start endpoint drag if near a port, else select element
      const port = nearestPort(l, wx, wy, 70);
      if (port) {
        dragRef.current.kind = "endpoint";
        dragRef.current.endpoint = { elId: port.elId, field: port.port };
        return;
      }
      const hit = nearestElement(l, wx, wy, 80);
      props.onSelectElement?.(hit ? `element:${hit}` : null);
    }
  }

  return (
    <canvas
      ref={canvasRef}
      className="track-canvas"
      onWheel={onWheel}
      onMouseDown={onMouseDown}
      onMouseMove={onMouseMove}
      onMouseUp={onMouseUp}
      onClick={onClick}
    />
  );
}

// ---------------------------------------------------------------------------
// Rendering

function render(canvas: HTMLCanvasElement, view: View, props: Props,
                occupancy: Record<string, string[]>, reserved: Set<string>,
                ghost: [number, number][] | null) {
  const dpr = window.devicePixelRatio || 1;
  const w = canvas.clientWidth, h = canvas.clientHeight;
  if (canvas.width !== w * dpr || canvas.height !== h * dpr) {
    canvas.width = w * dpr; canvas.height = h * dpr;
  }
  const ctx = canvas.getContext("2d")!;
  ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
  ctx.fillStyle = "#10151c";
  ctx.fillRect(0, 0, w, h);
  ctx.translate(w / 2, h / 2);
  ctx.scale(view.scale, view.scale);
  ctx.translate(-view.cx, -view.cy);

  const { layout, live } = props;
  const lw = 10;

  // segments
  for (const s of layout.segments) {
    const occ = s.block_id && (occupancy[s.block_id]?.length ?? 0) > 0;
    const res = s.block_id && reserved.has(s.block_id);
    ctx.strokeStyle = occ ? "#e5484d" : res ? "#d8a013" : s.kind === "station" ? "#7c8fa6" : s.kind === "siding" ? "#5f7290" : "#8fa3bd";
    ctx.lineWidth = s.kind === "station" ? lw + 4 : lw;
    ctx.lineCap = "round";
    ctx.beginPath();
    const pts = segPoints(s);
    ctx.moveTo(pts[0][0], pts[0][1]);
    for (let i = 1; i < pts.length; i++) ctx.lineTo(pts[i][0], pts[i][1]);
    ctx.stroke();
    if (s.platform) {
      ctx.fillStyle = "#93a7c4";
      ctx.font = "42px sans-serif";
      ctx.fillText(s.platform, s.ax + 30, s.ay - 40);
    }
  }

  // turnouts
  for (const t of layout.turnouts) {
    const st = live?.turnouts[t.id];
    const pos = st?.position ?? t.position;
    const failed = st?.failed ?? t.failed;
    const occ = t.block_id && (occupancy[t.block_id]?.length ?? 0) > 0;
    const lines = turnoutLines(t);
    for (const branch of ["normal", "reverse"] as const) {
      const active = pos === branch;
      ctx.strokeStyle = failed ? "#7a2c30" : active ? (occ ? "#e5484d" : "#9fd3a8") : "#3d4c60";
      ctx.lineWidth = active ? lw : lw - 3;
      ctx.beginPath();
      const pts = lines[branch];
      ctx.moveTo(pts[0][0], pts[0][1]);
      for (let i = 1; i < pts.length; i++) ctx.lineTo(pts[i][0], pts[i][1]);
      ctx.stroke();
    }
    // heel marker
    ctx.fillStyle = failed ? "#e5484d" : "#c9d6e8";
    ctx.beginPath();
    ctx.arc(t.hx, t.hy, 16, 0, Math.PI * 2);
    ctx.fill();
    if (failed) {
      ctx.fillStyle = "#10151c";
      ctx.font = "bold 26px sans-serif";
      ctx.fillText("!", t.hx - 5, t.hy + 9);
    }
    ctx.fillStyle = "#93a7c4";
    ctx.font = "34px sans-serif";
    ctx.fillText(t.name || t.id, t.hx + 22, t.hy - 22);
  }

  // signals
  for (const s of layout.signals) {
    const aspect = live?.signals[s.id] ?? s.aspect;
    ctx.fillStyle = "#222c38";
    ctx.fillRect(s.x - 9, s.y - 46, 18, 40);
    ctx.fillStyle = ASPECT_COLOR[aspect] ?? "#e5484d";
    ctx.beginPath();
    ctx.arc(s.x, s.y - 36, 9, 0, Math.PI * 2);
    ctx.fill();
    if (aspect === "double_yellow") {
      ctx.beginPath();
      ctx.arc(s.x, s.y - 18, 9, 0, Math.PI * 2);
      ctx.fill();
    }
    ctx.fillStyle = "#6b7f9c";
    ctx.font = "28px sans-serif";
    ctx.fillText(s.name || s.id, s.x + 14, s.y - 40);
  }

  // trains
  for (const tr of live?.trains ?? []) {
    if (tr.x == null || tr.y == null) continue;
    ctx.save();
    ctx.translate(tr.x, tr.y);
    ctx.fillStyle = tr.estop ? "#e5484d" : tr.direction < 0 ? "#d8a013" : "#4fa3ff";
    ctx.beginPath();
    ctx.roundRect(-28, -14, 56, 28, 8);
    ctx.fill();
    ctx.fillStyle = "#0c1016";
    ctx.font = "bold 20px sans-serif";
    ctx.textAlign = "center";
    ctx.fillText(tr.direction < 0 ? "◂" : "▸", 0, 7);
    ctx.textAlign = "left";
    ctx.fillStyle = "#e8eef7";
    ctx.font = "32px sans-serif";
    ctx.fillText(`${tr.name}  ${tr.scale_mph.toFixed(0)} mph`, 34, 10);
    ctx.restore();
  }

  // editor ghost
  if (ghost && ghost.length) {
    ctx.strokeStyle = "#4fa3ff";
    ctx.setLineDash([12, 10]);
    ctx.lineWidth = 6;
    ctx.beginPath();
    ctx.moveTo(ghost[0][0], ghost[0][1]);
    for (let i = 1; i < ghost.length; i++) ctx.lineTo(ghost[i][0], ghost[i][1]);
    ctx.stroke();
    ctx.setLineDash([]);
  }
}

// ---------------------------------------------------------------------------
// Geometry helpers

function layoutBounds(layout: Layout) {
  let minX = Infinity, minY = Infinity, maxX = -Infinity, maxY = -Infinity;
  const eat = (x: number, y: number) => {
    minX = Math.min(minX, x); minY = Math.min(minY, y);
    maxX = Math.max(maxX, x); maxY = Math.max(maxY, y);
  };
  layout.segments.forEach((s) => segPoints(s).forEach(([x, y]) => eat(x, y)));
  layout.turnouts.forEach((t) => Object.values({ h: [t.hx, t.hy], n: [t.nx, t.ny], r: [t.rx, t.ry] })
    .forEach(([x, y]) => eat(x, y)));
  if (!isFinite(minX)) return null;
  return { cx: (minX + maxX) / 2, cy: (minY + maxY) / 2, w: maxX - minX, h: maxY - minY };
}

function distToTurnout(t: Turnout, x: number, y: number) {
  return Math.min(Math.hypot(t.hx - x, t.hy - y), Math.hypot(t.nx - x, t.ny - y),
                  Math.hypot(t.rx - x, t.ry - y));
}

function nearestElement(l: Layout, x: number, y: number, maxD: number): string | null {
  let best: string | null = null; let bd = maxD;
  for (const s of l.segments) {
    const pts = segPoints(s);
    for (let i = 1; i < pts.length; i++) {
      const d = distToSeg(x, y, pts[i - 1], pts[i]);
      if (d < bd) { bd = d; best = s.id; }
    }
  }
  for (const t of l.turnouts) {
    const d = distToTurnout(t, x, y);
    if (d < bd) { bd = d; best = t.id; }
  }
  return best;
}

function nearestPort(l: Layout, x: number, y: number, maxD: number):
  { elId: string; port: string } | null {
  let best: { elId: string; port: string } | null = null; let bd = maxD;
  for (const s of l.segments) {
    const ports: [string, number, number][] = [["a", s.ax, s.ay], ["b", s.bx, s.by]];
    s.via?.forEach(([vx, vy], i) => ports.push([`via${i}`, vx, vy]));
    for (const [p, px, py] of ports) {
      const d = Math.hypot(px - x, py - y);
      if (d < bd) { bd = d; best = { elId: s.id, port: p }; }
    }
  }
  for (const t of l.turnouts) {
    for (const [p, px, py] of [["heel", t.hx, t.hy], ["normal", t.nx, t.ny], ["reverse", t.rx, t.ry]] as const) {
      const d = Math.hypot(px - x, py - y);
      if (d < bd) { bd = d; best = { elId: t.id, port: p }; }
    }
  }
  return best;
}

function portCoord(l: Layout, elId: string, port: string): [number, number] {
  const s = l.segments.find((s) => s.id === elId);
  if (s) return port === "a" ? [s.ax, s.ay] : [s.bx, s.by];
  const t = l.turnouts.find((t) => t.id === elId)!;
  return port === "heel" ? [t.hx, t.hy] : port === "normal" ? [t.nx, t.ny] : [t.rx, t.ry];
}

function snapToPort(l: Layout, x: number, y: number, excludeId?: string): [number, number] {
  // snap to existing ports within 25mm so new track connects
  let best: [number, number] | null = null; let bd = 25;
  for (const s of l.segments) {
    if (s.id === excludeId) continue;
    for (const [px, py] of [[s.ax, s.ay], [s.bx, s.by]]) {
      const d = Math.hypot(px - x, py - y);
      if (d < bd) { bd = d; best = [px, py]; }
    }
  }
  for (const t of l.turnouts) {
    if (t.id === excludeId) continue;
    for (const [px, py] of [[t.hx, t.hy], [t.nx, t.ny], [t.rx, t.ry]]) {
      const d = Math.hypot(px - x, py - y);
      if (d < bd) { bd = d; best = [px, py]; }
    }
  }
  return best ?? [x, y];
}

function distToSeg(x: number, y: number, a: [number, number], b: [number, number]) {
  const dx = b[0] - a[0], dy = b[1] - a[1];
  const len2 = dx * dx + dy * dy || 1;
  const t = Math.max(0, Math.min(1, ((x - a[0]) * dx + (y - a[1]) * dy) / len2));
  return Math.hypot(x - (a[0] + t * dx), y - (a[1] + t * dy));
}

function nextId(l: Layout, prefix: string) {
  let n = 1;
  const all = new Set([...l.segments.map((s) => s.id), ...l.turnouts.map((t) => t.id),
                       ...l.signals.map((s) => s.id)]);
  while (all.has(`${prefix}${n}`)) n++;
  return `${prefix}${n}`;
}

function recompute(l: Layout): Layout {
  for (const s of l.segments) {
    if (!s.length_mm || s.length_mm <= 0) {
      let len = 0;
      const pts = segPoints(s);
      for (let i = 1; i < pts.length; i++)
        len += Math.hypot(pts[i][0] - pts[i - 1][0], pts[i][1] - pts[i - 1][1]);
      s.length_mm = Math.max(len, 1);
    }
  }
  return l;
}
