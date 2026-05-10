// WebSocket hook for real-time station updates.
// Connects to the API WebSocket endpoint and invalidates TanStack Query caches
// when station_update messages arrive.

import { useEffect, useRef, useCallback } from "react";
import { useQueryClient } from "@tanstack/react-query";

const ACCESS_TOKEN_KEY = "teleop-access-token";
const API_BASE = process.env.PUBLIC_API_URL || "http://localhost:8000";

function deriveWsUrl(base: string): string {
  return base.replace(/^http/, "ws");
}

export function useStationWebSocket() {
  const queryClient = useQueryClient();
  const wsRef = useRef<WebSocket | null>(null);
  const reconnectTimeoutRef = useRef<ReturnType<typeof setTimeout> | null>(null);
  const backoffRef = useRef(1000);
  const mountedRef = useRef(true);

  const connect = useCallback(() => {
    const token = localStorage.getItem(ACCESS_TOKEN_KEY);
    if (!token) return;

    // Prevent duplicate connections
    if (wsRef.current?.readyState === WebSocket.OPEN ||
        wsRef.current?.readyState === WebSocket.CONNECTING) {
      return;
    }

    const wsBase = deriveWsUrl(API_BASE);
    // Connect without token in query params for security
    const ws = new WebSocket(`${wsBase}/api/v1/ws`);
    wsRef.current = ws;

    ws.onopen = () => {
      // Send authentication as first message for improved security
      ws.send(JSON.stringify({ type: "auth", token }));
      
      // Reset backoff on successful connection
      backoffRef.current = 1000;
    };

    ws.onmessage = (event) => {
      try {
        const data = JSON.parse(event.data);
        if (data.type === "station_update") {
          // WebSocket is the primary real-time channel — invalidate and
          // refetch immediately.  Polling (60s) is only the fallback when
          // the WS connection is down.
          queryClient.invalidateQueries({ queryKey: ["stations"] });
          queryClient.invalidateQueries({ queryKey: ["dashboard-overview"] });
        }
      } catch {
        // Ignore malformed messages
      }
    };

    ws.onclose = () => {
      wsRef.current = null;
      if (!mountedRef.current) return;

      // Reconnect with exponential backoff
      const delay = backoffRef.current;
      backoffRef.current = Math.min(delay * 2, 30_000);
      reconnectTimeoutRef.current = setTimeout(connect, delay);
    };

    ws.onerror = () => {
      // onclose will fire after onerror, triggering reconnect
    };
  }, [queryClient]);

  useEffect(() => {
    mountedRef.current = true;
    connect();

    return () => {
      mountedRef.current = false;

      if (reconnectTimeoutRef.current) {
        clearTimeout(reconnectTimeoutRef.current);
        reconnectTimeoutRef.current = null;
      }

      if (wsRef.current) {
        wsRef.current.close();
        wsRef.current = null;
      }
    };
  }, [connect]);
}
