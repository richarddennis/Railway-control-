import { useEffect, useRef } from "react";
import type { EventItem } from "../types";

const LEVEL_CLASS: Record<string, string> = {
  critical: "ev-critical", warning: "ev-warning", info: "ev-info", debug: "ev-debug",
};

export default function EventLog({ events }: { events: EventItem[] }) {
  const ref = useRef<HTMLDivElement>(null);
  useEffect(() => {
    ref.current?.scrollTo({ top: ref.current.scrollHeight });
  }, [events.length]);

  return (
    <div className="event-log" ref={ref}>
      {[...events].reverse().map((e) => (
        <div key={e.id} className={`event ${LEVEL_CLASS[e.level] ?? ""}`}>
          <span className="muted">{new Date(e.ts * 1000).toLocaleTimeString()}</span>{" "}
          <span className="muted">[{e.source}]</span> {e.message}
        </div>
      ))}
      {!events.length && <div className="panel-empty">No events yet.</div>}
    </div>
  );
}
