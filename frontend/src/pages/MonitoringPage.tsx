import { useQueryClient } from "@tanstack/react-query";
import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { api } from "../api/client";
import type { Alert } from "../api/types";
import { ConnectionIndicator } from "../components/Layout";
import { Button, Card, EmptyState, ErrorBox, Loading, PageHeader, RiskBadge, Select, StatusBadge } from "../components/ui";
import { keys, useAlerts, useApiMutation, useEquipmentList, useFacilities } from "../hooks/queries";
import { fmtNum, fmtPct, fmtRelative } from "../lib/format";
import { can } from "../lib/permissions";
import { useAppSelector } from "../store";
import { RiskChart, SensorChart } from "./AssetDetailPage";

const EVENT_LABEL: Record<string, string> = {
  "reading.ingested": "Reading ingested",
  "prediction.created": "Prediction",
  "alert.created": "Alert raised",
  "alert.updated": "Alert updated",
  "work_order.updated": "Work order updated",
  "part.low_stock": "Low stock",
};

export function MonitoringPage() {
  const user = useAppSelector((s) => s.auth.user);
  const { events, connection, lastEventAt } = useAppSelector((s) => s.live);
  const [facility, setFacility] = useState("");
  const facilities = useFacilities();
  // Polling is the fallback while the socket is down.
  const polling = connection !== "open";
  const assets = useEquipmentList({ facility_id: facility || undefined, limit: 100 });
  const alerts = useAlerts({ status: "ACTIVE", limit: 20, facility_id: facility || undefined });
  const [selected, setSelected] = useState<string | null>(null);
  const ack = useApiMutation((a: Alert) => api<Alert>(`/alerts/${a.id}/ack`, { method: "POST" }), [keys.alerts, keys.analytics]);

  const engines = (assets.data?.items ?? []).filter((a) => a.sensor_schema === "cmapss_fd001_v1");
  const sorted = [...engines].sort((a, b) => (b.latest_risk?.probability ?? -1) - (a.latest_risk?.probability ?? -1));
  const current = selected ?? sorted[0]?.id ?? null;
  const currentAsset = engines.find((e) => e.id === current);

  return (
    <div className="space-y-5">
      <PageHeader
        title="Live monitoring"
        subtitle={
          <span className="flex items-center gap-3">
            <ConnectionIndicator />
            <span>{lastEventAt ? `last event ${fmtRelative(lastEventAt)}` : "no events yet"}</span>
            {polling && <span className="text-amber-700">Updates are fetched periodically until the live connection returns.</span>}
          </span>
        }
        actions={
          <div className="w-48">
            <Select label="Facility" value={facility} onChange={(e) => setFacility(e.target.value)}>
              <option value="">All facilities</option>
              {(facilities.data ?? []).map((f) => (
                <option key={f.id} value={f.id}>
                  {f.name}
                </option>
              ))}
            </Select>
          </div>
        }
      />
      <PollWhileOffline enabled={polling} />

      <div className="grid gap-4 lg:grid-cols-[15rem_minmax(0,1fr)] 2xl:grid-cols-[16rem_minmax(0,1fr)_20rem]">
        <Card title={`Engines (${engines.length})`} padded={false}>
          {assets.isLoading ? (
            <Loading />
          ) : (
            <ul className="max-h-[38rem] divide-y divide-slate-100 overflow-auto">
              {sorted.map((e) => (
                <li key={e.id}>
                  <button onClick={() => setSelected(e.id)} className={`flex w-full items-center justify-between gap-2 px-3 py-2 text-left hover:bg-slate-50 ${e.id === current ? "bg-blue-50" : ""}`} aria-pressed={e.id === current}>
                    <span>
                      <span className="block text-sm font-medium text-slate-800">{e.asset_tag}</span>
                      <span className="text-xs text-slate-500">
                        cycle {e.latest_cycle ?? "—"} · RUL {fmtNum(e.latest_risk?.predicted_rul_cycles)}
                      </span>
                    </span>
                    <span className="flex flex-col items-end gap-0.5">
                      <RiskBadge level={e.latest_risk?.risk_level} />
                      <span className="text-[11px] tabular-nums text-slate-500">{fmtPct(e.latest_risk?.probability, 1)}</span>
                    </span>
                  </button>
                </li>
              ))}
            </ul>
          )}
        </Card>

        <div className="min-w-0 space-y-4">
          {currentAsset ? (
            <>
              <Card
                title={
                  <span>
                    {currentAsset.asset_tag} · {currentAsset.name}
                  </span>
                }
                actions={
                  <Link to={`/assets/${currentAsset.id}`} className="text-xs text-blue-700 hover:underline">
                    Asset detail
                  </Link>
                }
              >
                <SensorChart equipmentId={currentAsset.id} selected={["s4", "s11", "s15"]} />
              </Card>
              <Card title="Failure risk and RUL">
                <RiskChart equipmentId={currentAsset.id} />
              </Card>
            </>
          ) : (
            <EmptyState title="No engines with telemetry in this scope" />
          )}
        </div>

        <div className="grid content-start gap-4 lg:col-span-2 lg:grid-cols-2 2xl:col-span-1 2xl:grid-cols-1">
          <Card title="Alert feed" padded={false}>
            <ErrorBox error={ack.error} className="m-3" />
            {alerts.data?.items.length ? (
              <ul className="max-h-80 divide-y divide-slate-100 overflow-auto">
                {alerts.data.items.map((a) => (
                  <li key={a.id} className="space-y-1 px-3 py-2">
                    <div className="flex items-center justify-between gap-2">
                      <button className="text-sm font-medium text-blue-800 hover:underline" onClick={() => setSelected(a.equipment_id)}>
                        {a.asset_tag}
                      </button>
                      <span className="flex gap-1">
                        <RiskBadge level={a.severity} />
                        <StatusBadge status={a.status} />
                      </span>
                    </div>
                    <p className="text-xs text-slate-600">{a.message}</p>
                    <div className="flex items-center justify-between">
                      <span className="text-[11px] text-slate-400">
                        {a.occurrences > 1 ? `${a.occurrences} predictions · ` : ""}
                        {fmtRelative(a.updated_at)}
                      </span>
                      {a.status === "OPEN" && can(user, "alerts.ack") && (
                        <Button size="sm" variant="secondary" loading={ack.isPending && ack.variables?.id === a.id} onClick={() => ack.mutate(a)}>
                          Acknowledge
                        </Button>
                      )}
                    </div>
                  </li>
                ))}
              </ul>
            ) : (
              <div className="p-3">
                <EmptyState title="No active alerts" />
              </div>
            )}
          </Card>
          <Card title="Event stream">
            {events.length ? (
              <ol className="max-h-72 space-y-1.5 overflow-auto text-xs" aria-live="polite">
                {events.map((e) => (
                  <li key={e.event_id} className="flex justify-between gap-2">
                    <span className="text-slate-700">
                      {EVENT_LABEL[e.type] ?? e.type}
                      {e.cycle ? ` · c${e.cycle}` : ""}
                      {e.risk_level ? ` · ${e.risk_level.toLowerCase()}` : ""}
                      {e.status ? ` · ${String(e.status).toLowerCase()}` : ""}
                    </span>
                    <time className="shrink-0 text-slate-400">{new Date(e.at).toLocaleTimeString()}</time>
                  </li>
                ))}
              </ol>
            ) : (
              <EmptyState title="Waiting for events">Run scripts/replay.py to stream the held-back test cycles.</EmptyState>
            )}
          </Card>
        </div>
      </div>
    </div>
  );
}

/** While the socket is down, refetch the live views every 10 s. */
function PollWhileOffline({ enabled }: { enabled: boolean }) {
  const qc = useQueryClient();
  useEffect(() => {
    if (!enabled) return;
    const t = window.setInterval(() => [keys.equipment, keys.alerts, keys.sensors, keys.predictions].forEach((k) => qc.invalidateQueries({ queryKey: k })), 10_000);
    return () => window.clearInterval(t);
  }, [enabled, qc]);
  return null;
}
