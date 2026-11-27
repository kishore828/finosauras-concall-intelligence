"use client";

import Link from "next/link";
import { useEvents } from "@/lib/useEvents";
import { SectionTitle } from "./ui";

const EVENT_COLORS: Record<string, string> = {
  "filing.state": "text-sky-300",
  "summary.created": "text-accent-400",
};

function relative(ts: string) {
  const parsed = Date.parse(ts);
  if (Number.isNaN(parsed)) return ts;
  const seconds = Math.max(0, Math.round((Date.now() - parsed) / 1000));
  if (seconds < 60) return `${seconds}s ago`;
  const minutes = Math.round(seconds / 60);
  if (minutes < 60) return `${minutes}m ago`;
  return `${Math.round(minutes / 60)}h ago`;
}

export function LiveFeed({ compact = false }: { compact?: boolean }) {
  const { events, status, transport } = useEvents(compact ? 12 : 40);

  const label =
    status === "live" && transport === "ws"
      ? "WebSocket connected"
      : status === "live" && transport === "sse"
        ? "SSE fallback (WS unavailable)"
        : status === "connecting"
          ? "connecting…"
          : "stream disconnected";

  return (
    <section>
      <SectionTitle
        title="Live pipeline feed"
        right={
          <span className="flex items-center gap-1.5 text-xs text-mist-400">
            <span
              className={`h-2 w-2 rounded-full ${
                status === "live" && transport === "ws"
                  ? "pulse-dot bg-accent-500"
                  : status === "live" && transport === "sse"
                    ? "bg-amber-400"
                    : status === "connecting"
                      ? "bg-amber-400"
                      : "bg-red-400"
              }`}
              aria-hidden
            />
            {label}
          </span>
        }
      />
      <div className="card min-h-40 divide-y divide-ink-700/60">
        {events.length === 0 ? (
          <div className="px-4 py-8 text-center text-xs text-mist-400">
            Waiting for pipeline events… They appear here in real time as
            filings move through download → extraction → summarisation.
          </div>
        ) : (
          events.map((event) => (
            <div key={event.event_id} className="flex items-start gap-3 px-4 py-2.5">
              <span
                className={`mt-0.5 font-mono text-[10px] uppercase ${
                  EVENT_COLORS[event.type] ?? "text-mist-400"
                }`}
              >
                {event.type}
              </span>
              <span className="min-w-0 flex-1 text-xs text-mist-300">
                {event.company ? (
                  <Link
                    className="font-medium text-mist-200 hover:text-accent-400"
                    href={
                      event.type === "summary.created" && event.filing_id
                        ? `/filings/${event.filing_id}`
                        : "/filings"
                    }
                  >
                    {event.company}
                  </Link>
                ) : null}{" "}
                <span className="text-mist-400">{event.message}</span>
              </span>
              <span className="tabular shrink-0 text-[10px] text-mist-400">
                {relative(event.ts)}
              </span>
            </div>
          ))
        )}
      </div>
    </section>
  );
}
