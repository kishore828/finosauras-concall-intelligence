"use client";

import { useEffect, useRef, useState } from "react";
import { useSWRConfig } from "swr";
import type { PipelineEventMessage } from "./types";

const WS_KEEPALIVE_MS = 20000;
const WS_FAILURES_BEFORE_SSE = 2;

export type EventTransport = "ws" | "sse" | "none";

function resolveWsUrl(): string {
  const wsProtocol = location.protocol === "https:" ? "wss" : "ws";
  const configured = process.env.NEXT_PUBLIC_WS_URL;
  if (configured) {
    if (location.protocol === "https:" && configured.startsWith("ws://")) {
      return configured.replace(/^ws:\/\//, "wss://");
    }
    return configured;
  }
  if (location.port === "3000") {
    return `${wsProtocol}://${location.hostname}:8000/ws/events`;
  }
  return `${wsProtocol}://${location.host}/ws/events`;
}

/**
 * Live pipeline event stream: WebSocket (/ws/events) first with bounded
 * exponential backoff + jitter, explicit SSE fallback only after consecutive
 * WS failures (so SSE never conceals a broken WebSocket), and automatic SWR
 * revalidation when summary.created or filing.state events arrive.
 */
export function useEvents(maxEvents = 40) {
  const [events, setEvents] = useState<PipelineEventMessage[]>([]);
  const [status, setStatus] = useState<"connecting" | "live" | "offline">(
    "connecting",
  );
  const [transport, setTransport] = useState<EventTransport>("none");
  const { mutate } = useSWRConfig();

  const sourceRef = useRef<EventSource | null>(null);
  const socketRef = useRef<WebSocket | null>(null);
  const retryRef = useRef(0);
  const wsFailuresRef = useRef(0);
  const lastMessageAtRef = useRef<number>(0);

  useEffect(() => {
    let cancelled = false;
    let reconnectTimer: ReturnType<typeof setTimeout> | null = null;

    const revalidateRelated = (event: PipelineEventMessage) => {
      void mutate((key) => {
        if (typeof key !== "string") return false;
        if (
          key.startsWith("/api/v1/stats") ||
          key.startsWith("/api/v1/filings") ||
          key.startsWith("/api/v1/summaries") ||
          key.startsWith("/api/v1/jobs")
        ) {
          return true;
        }
        if (event.filing_id && key === `/api/v1/filings/${event.filing_id}`) {
          return true;
        }
        return false;
      });
    };

    const push = (event: PipelineEventMessage) => {
      if (cancelled || !event?.type) return;
      lastMessageAtRef.current = Date.now();
      if (event.type === "keepalive" || event.type === "connected") {
        return;
      }
      setEvents((prev) => {
        if (event.event_id && prev.some((p) => p.event_id === event.event_id)) {
          return prev;
        }
        return [event, ...prev].slice(0, maxEvents);
      });
      if (event.type === "summary.created" || event.type === "filing.state") {
        revalidateRelated(event);
      }
    };

    const clearTimers = () => {
      if (reconnectTimer) {
        clearTimeout(reconnectTimer);
        reconnectTimer = null;
      }
    };

    const clearConnections = () => {
      clearTimers();
      if (sourceRef.current) {
        sourceRef.current.close();
        sourceRef.current = null;
      }
      if (socketRef.current) {
        const sock = socketRef.current;
        socketRef.current = null;
        sock.onopen = null;
        sock.onmessage = null;
        sock.onerror = null;
        sock.onclose = null;
        if (sock.readyState === WebSocket.OPEN) {
          sock.close(1000, "component unmount");
        }
      }
    };

    const scheduleReconnect = (next: () => void) => {
      if (cancelled) return;
      clearTimers();
      retryRef.current += 1;
      const base = Math.min(15000, 1000 * 2 ** Math.min(retryRef.current, 4));
      const jitter = Math.round(Math.random() * 500);
      reconnectTimer = setTimeout(next, base + jitter);
    };

    const connectSse = () => {
      if (cancelled) return;
      if (sourceRef.current) {
        sourceRef.current.close();
      }
      const source = new EventSource("/api/v1/events/stream");
      sourceRef.current = source;
      setTransport("sse");
      source.onopen = () => {
        if (cancelled) {
          source.close();
          return;
        }
        lastMessageAtRef.current = Date.now();
        setStatus("live");
        setTransport("sse");
        retryRef.current = 0;
      };
      source.onmessage = (message) => {
        try {
          push(JSON.parse(message.data) as PipelineEventMessage);
        } catch {
          /* malformed event ignored */
        }
      };
      source.onerror = () => {
        if (cancelled) return;
        setStatus("offline");
        setTransport("none");
        source.close();
        sourceRef.current = null;
        scheduleReconnect(connectWs);
      };
    };

    const connectWs = () => {
      if (cancelled) return;
      if (socketRef.current && socketRef.current.readyState <= WebSocket.OPEN) {
        return;
      }
      const wsUrl = resolveWsUrl();
      let socket: WebSocket;
      try {
        socket = new WebSocket(wsUrl);
      } catch {
        wsFailuresRef.current += 1;
        if (wsFailuresRef.current >= WS_FAILURES_BEFORE_SSE) {
          connectSse();
        } else {
          scheduleReconnect(connectWs);
        }
        return;
      }
      socketRef.current = socket;
      socket.onopen = () => {
        if (cancelled) {
          socket.close(1000, "cancelled");
          return;
        }
        lastMessageAtRef.current = Date.now();
        wsFailuresRef.current = 0;
        retryRef.current = 0;
        setStatus("live");
        setTransport("ws");
      };
      socket.onmessage = (message) => {
        try {
          push(JSON.parse(message.data) as PipelineEventMessage);
        } catch {
          /* malformed event ignored */
        }
      };
      socket.onclose = () => {
        if (cancelled) return;
        if (socketRef.current === socket) {
          socketRef.current = null;
        }
        wsFailuresRef.current += 1;
        setStatus("offline");
        setTransport("none");
        if (wsFailuresRef.current >= WS_FAILURES_BEFORE_SSE) {
          scheduleReconnect(connectSse);
        } else {
          scheduleReconnect(connectWs);
        }
      };
      socket.onerror = () => {
        if (socket.readyState === WebSocket.OPEN) {
          socket.close();
        }
      };
    };

    const watchdog = setInterval(() => {
      if (cancelled) return;
      const elapsed = Date.now() - lastMessageAtRef.current;
      if (
        lastMessageAtRef.current > 0 &&
        elapsed > WS_KEEPALIVE_MS * 2.5
      ) {
        setStatus("offline");
        if (socketRef.current?.readyState === WebSocket.OPEN) {
          socketRef.current.close();
        }
      }
    }, 5000);

    connectWs();

    return () => {
      cancelled = true;
      clearInterval(watchdog);
      clearConnections();
    };
  }, [maxEvents, mutate]);

  return { events, status, transport };
}
