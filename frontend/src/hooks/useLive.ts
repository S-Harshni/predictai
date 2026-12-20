import { useQueryClient } from "@tanstack/react-query";
import { useEffect } from "react";
import { getAccessToken, refreshSession, websocketUrl } from "../api/client";
import type { LiveEvent } from "../api/types";
import { live, useAppDispatch, useAppSelector } from "../store";
import { keys } from "./queries";

/** Which cached queries an event makes stale. Events are hints; the UI always refetches authoritative data. */
export function staleKeys(event: Pick<LiveEvent, "type">): ReadonlyArray<readonly string[]> {
  switch (event.type) {
    case "reading.ingested":
      return [keys.sensors, keys.equipment];
    case "prediction.created":
      return [keys.predictions, keys.equipment, keys.analytics];
    case "alert.created":
    case "alert.updated":
      return [keys.alerts, keys.equipment, keys.analytics, keys.notifications];
    case "work_order.updated":
      return [keys.workOrders, keys.schedule, keys.equipment, keys.analytics, keys.notifications, keys.parts];
    case "part.low_stock":
      return [keys.parts, keys.analytics];
    default:
      return [];
  }
}

export function backoffMs(attempt: number): number {
  return Math.min(1000 * 2 ** attempt, 30_000);
}

/** One authenticated socket per signed-in session, with exponential-backoff reconnect and polling as the fallback. */
export function useLiveUpdates() {
  const dispatch = useAppDispatch();
  const qc = useQueryClient();
  const signedIn = useAppSelector((s) => s.auth.status === "signed_in");

  useEffect(() => {
    if (!signedIn) return;
    let socket: WebSocket | null = null;
    let attempt = 0;
    let stopped = false;
    let timer: number | undefined;
    let pingTimer: number | undefined;

    const connect = async () => {
      if (stopped) return;
      dispatch(live.connection({ state: attempt === 0 ? "connecting" : "reconnecting", attempts: attempt }));
      let token = getAccessToken();
      if (!token && attempt > 0) token = (await refreshSession())?.access_token ?? null;
      socket = new WebSocket(websocketUrl());
      socket.onopen = () => socket?.send(JSON.stringify({ token }));
      socket.onmessage = (msg) => {
        if (msg.data === "pong") return;
        const event = JSON.parse(msg.data) as LiveEvent;
        if (event.type === "ready") {
          attempt = 0;
          dispatch(live.connection({ state: "open", attempts: 0 }));
          // anything missed while disconnected is picked up by refetching
          [keys.equipment, keys.alerts, keys.workOrders, keys.analytics].forEach((k) => qc.invalidateQueries({ queryKey: k }));
          return;
        }
        dispatch(live.received(event));
        staleKeys(event).forEach((k) => qc.invalidateQueries({ queryKey: k }));
      };
      socket.onclose = (ev) => {
        window.clearInterval(pingTimer);
        if (stopped) return;
        if (ev.code === 4401) void refreshSession(); // token expired: refresh before the next attempt
        attempt += 1;
        dispatch(live.connection({ state: navigator.onLine ? "reconnecting" : "offline", attempts: attempt }));
        timer = window.setTimeout(connect, backoffMs(attempt));
      };
      pingTimer = window.setInterval(() => socket?.readyState === WebSocket.OPEN && socket.send("ping"), 25_000);
    };

    void connect();
    return () => {
      stopped = true;
      window.clearTimeout(timer);
      window.clearInterval(pingTimer);
      socket?.close();
      dispatch(live.reset());
    };
  }, [signedIn, dispatch, qc]);
}
