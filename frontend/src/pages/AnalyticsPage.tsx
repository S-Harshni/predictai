import { useMemo, useState } from "react";
import { Link } from "react-router-dom";
import { api, download } from "../api/client";
import type { Report } from "../api/types";
import { PALETTE, Plot } from "../components/Plot";
import { Button, Card, EmptyState, ErrorBox, Input, Loading, PageHeader, Select, Stat, StatusBadge, td, th } from "../components/ui";
import { useApiMutation, useDowntime, useFacilities, useReports } from "../hooks/queries";
import { fmtDate, fmtMoney, fmtNum, fmtPct, titleCase } from "../lib/format";
import { can } from "../lib/permissions";
import { useAppSelector } from "../store";

const isoDay = (d: Date) => d.toISOString().slice(0, 10);

export function AnalyticsPage() {
  const user = useAppSelector((s) => s.auth.user);
  const [from, setFrom] = useState(() => isoDay(new Date(Date.now() - 180 * 86_400_000)));
  const [to, setTo] = useState(() => isoDay(new Date()));
  const [bucket, setBucket] = useState<"day" | "week" | "month">("month");
  const [facility, setFacility] = useState("");
  const facilities = useFacilities();
  const range = { from: new Date(from).toISOString(), to: new Date(new Date(to).getTime() + 86_400_000).toISOString() };
  const dt = useDowntime({ ...range, bucket, facility_id: facility || undefined });
  const reports = useReports();
  const [reportType, setReportType] = useState("work_orders");
  const requestReport = useApiMutation(() => api<Report>("/reports", { method: "POST", body: { report_type: reportType, ...range, facility_id: facility || null } }), [["reports"]]);
  const d = dt.data;

  const series = useMemo(() => {
    const s = d?.series ?? [];
    return [
      { type: "bar", name: "Unplanned (h)", x: s.map((r) => r.bucket), y: s.map((r) => r.unplanned_hours), marker: { color: PALETTE.red } },
      { type: "bar", name: "Maintenance (h)", x: s.map((r) => r.bucket), y: s.map((r) => r.planned_hours), marker: { color: PALETTE.blue } },
      { type: "scatter", mode: "lines+markers", name: "Cost (USD)", x: s.map((r) => r.bucket), y: s.map((r) => r.cost), yaxis: "y2", line: { color: PALETTE.slate } },
    ];
  }, [d]);
  const types = useMemo(() => {
    const t = d?.by_failure_type ?? [];
    return [{ type: "bar", orientation: "h", y: t.map((r) => r.failure_type), x: t.map((r) => r.hours), marker: { color: PALETTE.red }, hovertemplate: "%{y}: %{x} h<extra></extra>" }];
  }, [d]);

  return (
    <div className="space-y-5">
      <PageHeader
        title="Analytics"
        subtitle={
          <>
            KPIs from maintenance logs and failure history.{" "}
            <Link className="text-blue-700 hover:underline" to="/models">
              Model results
            </Link>
          </>
        }
      />
      <Card>
        <div className="grid gap-3 sm:grid-cols-4">
          <Input label="From" type="date" value={from} max={to} onChange={(e) => setFrom(e.target.value)} />
          <Input label="To" type="date" value={to} min={from} onChange={(e) => setTo(e.target.value)} />
          <Select label="Group by" value={bucket} onChange={(e) => setBucket(e.target.value as typeof bucket)}>
            <option value="day">Day</option>
            <option value="week">Week</option>
            <option value="month">Month</option>
          </Select>
          <Select label="Facility" value={facility} onChange={(e) => setFacility(e.target.value)}>
            <option value="">All facilities</option>
            {(facilities.data ?? []).map((f) => (
              <option key={f.id} value={f.id}>
                {f.name}
              </option>
            ))}
          </Select>
        </div>
      </Card>
      <ErrorBox error={dt.error} />
      {dt.isLoading ? (
        <Loading />
      ) : (
        d && (
          <>
            <div className="grid grid-cols-2 gap-3 md:grid-cols-3 2xl:grid-cols-6">
              <Stat label="Availability" value={fmtPct(d.kpis.availability, 2)} tone="good" />
              <Stat label="MTBF" value={`${fmtNum(d.kpis.mtbf_hours)} h`} hint="operating hours per failure" />
              <Stat label="MTTR" value={`${fmtNum(d.kpis.mttr_hours, 1)} h`} hint="unplanned downtime per failure" />
              <Stat label="Failures" value={d.kpis.failures} />
              <Stat label="Maintenance jobs" value={d.kpis.maintenance_jobs} hint={Object.entries(d.kpis.jobs_by_type).map(([k, v]) => `${v} ${k.toLowerCase()}`).join(" · ")} />
              <Stat label="Maintenance cost" value={fmtMoney(d.kpis.maintenance_cost)} hint={`labor ${fmtMoney(d.kpis.labor_cost)} · parts ${fmtMoney(d.kpis.parts_cost)}`} />
            </div>
            <div className="grid gap-4 xl:grid-cols-3">
              <Card title="Downtime and cost" className="xl:col-span-2">
                {d.series.length ? (
                  <Plot data={series} height={280} ariaLabel="Downtime hours and maintenance cost over time" layout={{ barmode: "stack", yaxis: { title: { text: "Hours" }, gridcolor: "#e2e8f0", rangemode: "tozero" }, yaxis2: { title: { text: "Cost (USD)" }, overlaying: "y", side: "right", rangemode: "tozero", showgrid: false }, margin: { l: 48, r: 60, t: 30, b: 40 } }} />
                ) : (
                  <EmptyState title="No downtime in this range" />
                )}
              </Card>
              <Card title="Unplanned downtime by failure type">
                {d.by_failure_type.length ? <Plot data={types} height={280} ariaLabel="Unplanned downtime hours per failure type" layout={{ margin: { l: 130, r: 10, t: 10, b: 30 } }} /> : <EmptyState title="No failures" />}
              </Card>
            </div>
            <Card title="Downtime ranking by asset" padded={false}>
              <div className="overflow-x-auto">
                <table className="w-full">
                  <thead className="bg-slate-50">
                    <tr>
                      <th className={th}>#</th>
                      <th className={th}>Asset</th>
                      <th className={`${th} text-right`}>Failures</th>
                      <th className={`${th} text-right`}>Unplanned h</th>
                      <th className={`${th} text-right`}>Maintenance h</th>
                      <th className={`${th} text-right`}>Cost</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-100">
                    {d.by_asset.map((r) => (
                      <tr key={r.equipment_id}>
                        <td className={td}>{r.downtime_rank}</td>
                        <td className={td}>
                          <Link className="text-blue-800 hover:underline" to={`/assets/${r.equipment_id}`}>
                            {r.asset_tag}
                          </Link>{" "}
                          <span className="text-xs text-slate-500">{r.name}</span>
                        </td>
                        <td className={`${td} text-right tabular-nums`}>{r.failures}</td>
                        <td className={`${td} text-right tabular-nums`}>{fmtNum(r.unplanned_hours, 1)}</td>
                        <td className={`${td} text-right tabular-nums`}>{fmtNum(r.planned_hours, 1)}</td>
                        <td className={`${td} text-right tabular-nums`}>{fmtMoney(r.cost)}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </Card>
          </>
        )
      )}
      <p className="text-xs text-slate-500">Historical maintenance and failure records in the demo are synthetic and labelled as such; telemetry comes from the NASA C-MAPSS FD001 simulation.</p>

      {can(user, "reports.create") && (
        <Card title="Export reports (CSV)">
          <div className="flex flex-wrap items-end gap-3">
            <div className="w-56">
              <Select label="Report" value={reportType} onChange={(e) => setReportType(e.target.value)}>
                <option value="work_orders">Work orders</option>
                <option value="predictions">Predictions</option>
                <option value="downtime">Downtime events</option>
                <option value="alerts">Alerts</option>
              </Select>
            </div>
            <Button loading={requestReport.isPending} onClick={() => requestReport.mutate(undefined)}>
              Generate for selected range
            </Button>
          </div>
          <ErrorBox error={requestReport.error} className="mt-3" />
          {reports.data && reports.data.length > 0 && (
            <table className="mt-4 w-full">
              <thead className="bg-slate-50">
                <tr>
                  <th className={th}>Report</th>
                  <th className={th}>Requested</th>
                  <th className={th}>Status</th>
                  <th className={`${th} text-right`}>Rows</th>
                  <th className={th} />
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {reports.data.map((r) => (
                  <tr key={r.id}>
                    <td className={td}>{titleCase(r.report_type)}</td>
                    <td className={td}>{fmtDate(r.created_at)}</td>
                    <td className={td}>
                      <StatusBadge status={r.status} />
                      {r.error && <span className="ml-1 text-xs text-red-700">{r.error}</span>}
                    </td>
                    <td className={`${td} text-right tabular-nums`}>{r.row_count ?? "—"}</td>
                    <td className={`${td} text-right`}>
                      {r.download_url && (
                        <Button size="sm" variant="secondary" onClick={() => void download(r.download_url!, `predictai-${r.report_type}.csv`)}>
                          Download
                        </Button>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </Card>
      )}
    </div>
  );
}
