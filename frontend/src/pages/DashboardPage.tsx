import { useMemo } from "react";
import { Link } from "react-router-dom";
import { PALETTE, Plot } from "../components/Plot";
import { Card, EmptyState, ErrorBox, Loading, PageHeader, PriorityBadge, RiskBadge, Stat, StatusBadge, td, th } from "../components/ui";
import { useAlerts, useDowntime, useOverview } from "../hooks/queries";
import { fmtDate, fmtNum, fmtPct, fmtRelative } from "../lib/format";
import { useAppSelector } from "../store";

export function DashboardPage() {
  const overview = useOverview({});
  const downtime = useDowntime({ bucket: "week" });
  const alerts = useAlerts({ status: "ACTIVE", limit: 6 });
  const events = useAppSelector((s) => s.live.events);
  const o = overview.data;

  const riskData = useMemo(() => {
    if (!o) return [];
    const levels = ["CRITICAL", "WARNING", "LOW"] as const;
    return [
      {
        type: "bar",
        orientation: "h",
        y: [...levels, "No prediction"],
        x: [...levels.map((l) => o.assets.by_risk[l] ?? 0), o.assets.without_prediction],
        marker: { color: [PALETTE.red, PALETTE.amber, PALETTE.green, "#cbd5e1"] },
        hovertemplate: "%{y}: %{x} assets<extra></extra>",
      },
    ];
  }, [o]);
  // Whole-number ticks without repeats: with small counts, Plotly would label 0.5 steps as "0 1 1 2 2".
  const riskMax = o ? Math.max(o.assets.without_prediction, ...Object.values(o.assets.by_risk)) : 0;

  const downtimeData = useMemo(() => {
    const s = downtime.data?.series ?? [];
    return [
      { type: "bar", name: "Unplanned (failures)", x: s.map((r) => r.bucket), y: s.map((r) => r.unplanned_hours), marker: { color: PALETTE.red } },
      { type: "bar", name: "Maintenance work", x: s.map((r) => r.bucket), y: s.map((r) => r.planned_hours), marker: { color: PALETTE.blue } },
    ];
  }, [downtime.data]);

  if (overview.isLoading) return <Loading label="Loading dashboard" />;
  if (overview.error) return <ErrorBox error={overview.error} />;
  if (!o) return null;
  const k = o.kpis;

  return (
    <div className="space-y-6">
      <PageHeader title="Operations dashboard" subtitle={`Last 90 days · updated ${fmtRelative(o.generated_at)}`} />
      <div className="grid grid-cols-2 gap-3 md:grid-cols-3 2xl:grid-cols-6">
        <Stat label="Assets" value={o.assets.total} hint={`${o.assets.by_status.UNDER_MAINTENANCE ?? 0} under maintenance`} />
        <Stat label="Critical risk" value={o.assets.by_risk.CRITICAL ?? 0} tone={(o.assets.by_risk.CRITICAL ?? 0) > 0 ? "danger" : "default"} hint={`${o.assets.by_risk.WARNING ?? 0} warning`} />
        <Stat label="Active alerts" value={o.alerts.active} tone={o.alerts.active ? "warning" : "default"} />
        <Stat label="Open work orders" value={o.work_orders.open} hint={<span className={o.work_orders.overdue ? "font-medium text-red-700" : undefined}>{o.work_orders.overdue} overdue</span>} />
        <Stat label="Availability" value={fmtPct(k.availability, 1)} tone="good" hint={`MTBF ${fmtNum(k.mtbf_hours)} h · MTTR ${fmtNum(k.mttr_hours, 1)} h`} />
        <Stat label="Downtime" value={`${fmtNum(k.downtime_hours)} h`} hint={`${k.failures} ${k.failures === 1 ? "failure" : "failures"} · ${o.parts_below_reorder} parts low`} />
      </div>

      <div className="grid gap-4 lg:grid-cols-3">
        <Card title="Risk distribution" className="lg:col-span-1">
          <Plot data={riskData} height={220} ariaLabel="Number of assets per risk level" layout={{ margin: { l: 90, r: 10, t: 5, b: 30 }, xaxis: { tickformat: "d", rangemode: "tozero", ...(riskMax <= 6 ? { dtick: 1 } : { nticks: 6 }), gridcolor: "#e2e8f0" } }} />
        </Card>
        <Card title="Downtime trend (hours per week)" className="lg:col-span-2">
          {downtime.data?.series.length ? (
            <Plot data={downtimeData} height={220} ariaLabel="Weekly downtime hours, unplanned versus maintenance" layout={{ barmode: "stack" }} />
          ) : (
            <EmptyState title="No downtime recorded in this period" />
          )}
        </Card>
      </div>

      <div className="grid gap-4 lg:grid-cols-2">
        <Card title="Highest-risk assets" padded={false} actions={<Link to="/assets" className="text-xs text-blue-700 hover:underline">All assets</Link>}>
          <table className="w-full">
            <thead className="bg-slate-50">
              <tr>
                <th className={th}>Asset</th>
                <th className={th}>Risk</th>
                <th className={`${th} text-right`}>P(fail ≤30)</th>
                <th className={`${th} text-right`}>RUL</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100">
              {o.top_risk.map((r) => (
                <tr key={r.equipment_id} className="hover:bg-slate-50">
                  <td className={`${td} whitespace-nowrap`}>
                    <Link to={`/assets/${r.equipment_id}`} className="font-medium text-blue-800 hover:underline">
                      {r.asset_tag}
                    </Link>
                    <span className="ml-2 text-xs text-slate-500">cycle {r.cycle}</span>
                  </td>
                  <td className={td}>
                    <RiskBadge level={r.risk_level} />
                  </td>
                  <td className={`${td} text-right tabular-nums`}>{fmtPct(r.probability, 1)}</td>
                  <td className={`${td} text-right tabular-nums`}>{fmtNum(r.predicted_rul_cycles)} cyc</td>
                </tr>
              ))}
            </tbody>
          </table>
        </Card>
        <Card title="Active alerts" padded={false} actions={<Link to="/monitoring" className="text-xs text-blue-700 hover:underline">Live monitoring</Link>}>
          {alerts.data?.items.length ? (
            <ul className="divide-y divide-slate-100">
              {alerts.data.items.map((a) => (
                <li key={a.id} className="flex items-start justify-between gap-3 px-4 py-2.5">
                  <div className="min-w-0">
                    <p className="truncate text-sm text-slate-800">{a.message}</p>
                    <p className="text-xs text-slate-500">
                      {a.recommended_action} · {fmtRelative(a.updated_at)}
                    </p>
                  </div>
                  <div className="flex shrink-0 flex-col items-end gap-1">
                    <RiskBadge level={a.severity} />
                    <StatusBadge status={a.status} />
                  </div>
                </li>
              ))}
            </ul>
          ) : (
            <div className="p-4">
              <EmptyState title="No active alerts" />
            </div>
          )}
        </Card>
      </div>

      <div className="grid gap-4 lg:grid-cols-2">
        <Card title="Upcoming maintenance" padded={false} actions={<Link to="/calendar" className="text-xs text-blue-700 hover:underline">Calendar</Link>}>
          {o.upcoming_maintenance.length ? (
            <ul className="divide-y divide-slate-100">
              {o.upcoming_maintenance.map((m) => (
                <li key={m.work_order_id + m.start_at} className="flex items-center justify-between gap-3 px-4 py-2.5">
                  <div className="min-w-0">
                    <Link to={`/work-orders/${m.work_order_id}`} className="block truncate text-sm font-medium text-blue-800 hover:underline">
                      #{m.number} {m.title}
                    </Link>
                    <p className="text-xs text-slate-500">
                      {m.asset_tag} · {m.technician} · {fmtDate(m.start_at)}
                    </p>
                  </div>
                  <PriorityBadge priority={m.priority} />
                </li>
              ))}
            </ul>
          ) : (
            <div className="p-4">
              <EmptyState title="Nothing scheduled" />
            </div>
          )}
        </Card>
        <Card title="Live activity">
          {events.length ? (
            <ul className="space-y-1.5 text-sm">
              {events.slice(0, 8).map((e) => (
                <li key={e.event_id} className="flex justify-between gap-2">
                  <span className="text-slate-700">
                    {e.type.replace(".", " ")} {e.cycle ? `· cycle ${e.cycle}` : ""} {e.risk_level ? `· ${e.risk_level.toLowerCase()}` : ""}
                  </span>
                  <span className="shrink-0 text-xs text-slate-400">{fmtRelative(e.at)}</span>
                </li>
              ))}
            </ul>
          ) : (
            <EmptyState title="Waiting for live events">Start the replay (scripts/replay.py) to stream telemetry.</EmptyState>
          )}
        </Card>
      </div>
    </div>
  );
}
