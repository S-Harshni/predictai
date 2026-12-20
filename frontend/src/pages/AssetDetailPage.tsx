import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useMemo, useState, type FormEvent } from "react";
import { Link, useParams } from "react-router-dom";
import { api } from "../api/client";
import type { Contribution, Equipment, PredictResult } from "../api/types";
import { CreateWorkOrderModal } from "../components/CreateWorkOrderModal";
import { PALETTE, Plot } from "../components/Plot";
import { Button, Card, EmptyState, ErrorBox, Input, Loading, Modal, PageHeader, PriorityBadge, RiskBadge, Select, StatusBadge, Tabs, td, th } from "../components/ui";
import { keys, runPrediction, useAlerts, useApiMutation, useEquipment, useEquipmentHistory, usePredictions, useSensors } from "../hooks/queries";
import { fmtDate, fmtMoney, fmtNum, fmtPct } from "../lib/format";
import { can } from "../lib/permissions";
import { useAppSelector } from "../store";

// FD001 sensors that carry degradation signal (constant channels are dropped by the ETL).
const SENSORS: Record<string, string> = {
  s2: "LPC outlet temp (T24)",
  s3: "HPC outlet temp (T30)",
  s4: "LPT outlet temp (T50)",
  s7: "HPC outlet pressure (P30)",
  s8: "Fan speed (Nf)",
  s9: "Core speed (Nc)",
  s11: "HPC static pressure (Ps30)",
  s12: "Fuel flow ratio (phi)",
  s13: "Corrected fan speed",
  s14: "Corrected core speed",
  s15: "Bypass ratio",
  s17: "Bleed enthalpy",
  s20: "HPT coolant bleed",
  s21: "LPT coolant bleed",
};

export function Explanation({ items }: { items: Contribution[] | null | undefined }) {
  if (!items?.length) return <p className="text-xs text-slate-500">No explanation available for this model.</p>;
  const max = Math.max(...items.map((i) => Math.abs(i.contribution)), 1e-9);
  return (
    <ul className="space-y-1" aria-label="Feature contributions">
      {items.map((i) => (
        <li key={i.feature} className="grid grid-cols-[minmax(0,7.5rem)_minmax(3rem,1fr)_3rem] items-center gap-2 text-xs">
          <span className="truncate font-mono text-slate-700" title={i.feature}>
            {i.feature}
          </span>
          <span className="relative h-2 rounded bg-slate-100">
            <span
              className={`absolute top-0 h-2 rounded ${i.contribution >= 0 ? "left-1/2 bg-red-500" : "right-1/2 bg-emerald-500"}`}
              style={{ width: `${(Math.abs(i.contribution) / max) * 50}%` }}
            />
          </span>
          <span className={`text-right tabular-nums ${i.contribution >= 0 ? "text-red-700" : "text-emerald-700"}`}>
            {i.contribution >= 0 ? "+" : ""}
            {i.contribution.toFixed(2)}
          </span>
        </li>
      ))}
      <li className="pt-1 text-[11px] text-slate-500">Red pushes risk up, green pushes it down (model-native contributions).</li>
    </ul>
  );
}

function EditAssetModal({ asset, open, onClose }: { asset: Equipment; open: boolean; onClose: () => void }) {
  const [form, setForm] = useState({ name: asset.name, serial_number: asset.serial_number, status: asset.status === "ARCHIVED" ? "ACTIVE" : asset.status });
  const save = useApiMutation(() => api<Equipment>(`/equipment/${asset.id}`, { method: "PATCH", body: { version: asset.version, ...form } }), [keys.equipment]);
  const submit = (e: FormEvent) => {
    e.preventDefault();
    save.mutate(undefined, { onSuccess: onClose });
  };
  return (
    <Modal
      open={open}
      onClose={onClose}
      title={`Edit ${asset.asset_tag}`}
      footer={
        <>
          <Button variant="secondary" onClick={onClose}>
            Cancel
          </Button>
          <Button type="submit" form="edit-asset" loading={save.isPending}>
            Save
          </Button>
        </>
      }
    >
      <form id="edit-asset" onSubmit={submit} className="space-y-3">
        <ErrorBox error={save.error} />
        {save.error && "code" in save.error && save.error.code === "STALE_VERSION" && <p className="text-xs text-slate-600">Close and reopen to load the latest version.</p>}
        <Input label="Name" required value={form.name} onChange={(e) => setForm({ ...form, name: e.target.value })} />
        <Input label="Serial number" required value={form.serial_number} onChange={(e) => setForm({ ...form, serial_number: e.target.value })} />
        <Select label="Status" value={form.status} onChange={(e) => setForm({ ...form, status: e.target.value as typeof form.status })}>
          <option value="ACTIVE">Active</option>
          <option value="UNDER_MAINTENANCE">Under maintenance</option>
          <option value="OUT_OF_SERVICE">Out of service</option>
        </Select>
      </form>
    </Modal>
  );
}

export function SensorChart({ equipmentId, selected }: { equipmentId: string; selected: string[] }) {
  const sensors = useSensors(equipmentId);
  const data = useMemo(() => {
    const items = sensors.data?.items ?? [];
    const colors = [PALETTE.blue, PALETTE.red, PALETTE.teal, PALETTE.violet];
    return selected.map((s, i) => {
      const values = items.map((r) => r.values[s]);
      const first = values.slice(0, 10);
      const base = first.reduce((a, b) => a + b, 0) / Math.max(first.length, 1);
      return {
        type: "scatter",
        mode: "lines",
        name: SENSORS[s] ?? s,
        x: items.map((r) => r.cycle),
        y: values.map((v) => ((v - base) / Math.abs(base || 1)) * 100),
        customdata: values,
        line: { color: colors[i % colors.length], width: 1.6 },
        hovertemplate: `${s}: %{customdata:.3f} (%{y:+.2f}%% vs start)<extra></extra>`,
      };
    });
  }, [sensors.data, selected]);
  if (sensors.isLoading) return <Loading label="Loading telemetry" />;
  if (!sensors.data?.items.length) return <EmptyState title="No telemetry stored for this asset" />;
  return <Plot data={data} height={260} ariaLabel="Selected sensor readings by cycle, as percent change from the first cycles" layout={{ xaxis: { title: { text: "Cycle" }, gridcolor: "#e2e8f0" }, yaxis: { title: { text: "% change vs start" }, gridcolor: "#e2e8f0" } }} />;
}

export function RiskChart({ equipmentId }: { equipmentId: string }) {
  const preds = usePredictions(equipmentId);
  const data = useMemo(() => {
    const items = [...(preds.data?.items ?? [])].reverse();
    return [
      { type: "scatter", mode: "lines+markers", name: "P(failure ≤30 cycles)", x: items.map((p) => p.cycle), y: items.map((p) => p.probability), line: { color: PALETTE.red }, marker: { size: 4 } },
      { type: "scatter", mode: "lines+markers", name: "Predicted RUL", x: items.map((p) => p.cycle), y: items.map((p) => p.predicted_rul_cycles), yaxis: "y2", line: { color: PALETTE.blue }, marker: { size: 4 } },
    ];
  }, [preds.data]);
  if (preds.isLoading) return <Loading />;
  if (!preds.data?.items.length) return <EmptyState title="No predictions yet">Predictions are produced after at least 30 cycles of telemetry.</EmptyState>;
  return (
    <Plot
      data={data}
      height={240}
      ariaLabel="Failure probability and predicted remaining useful life over cycles"
      layout={{ yaxis: { title: { text: "Probability" }, range: [0, 1.02], gridcolor: "#e2e8f0" }, yaxis2: { title: { text: "RUL (cycles)" }, overlaying: "y", side: "right", rangemode: "tozero" }, xaxis: { title: { text: "Cycle" }, gridcolor: "#e2e8f0" }, margin: { l: 48, r: 48, t: 30, b: 40 } }}
    />
  );
}

export function AssetDetailPage() {
  const { id } = useParams();
  const user = useAppSelector((s) => s.auth.user);
  const asset = useEquipment(id);
  const history = useEquipmentHistory(id);
  const preds = usePredictions(id);
  const alerts = useAlerts({ equipment_id: id, status: "ACTIVE", limit: 5 });
  const qc = useQueryClient();
  const [selected, setSelected] = useState<string[]>(["s4", "s11"]);
  const [tab, setTab] = useState<"maintenance" | "failures" | "work_orders">("work_orders");
  const [editing, setEditing] = useState(false);
  const [creatingWo, setCreatingWo] = useState(false);
  const [archiving, setArchiving] = useState(false);
  const predict = useMutation({
    mutationFn: () => runPrediction(asset.data!.asset_tag),
    onSuccess: () => [keys.predictions, keys.equipment, keys.alerts, keys.analytics].forEach((k) => qc.invalidateQueries({ queryKey: k })),
  });
  const archive = useApiMutation(() => api<Equipment>(`/equipment/${id}/archive`, { method: "POST", body: { version: asset.data!.version } }), [keys.equipment, keys.analytics]);

  if (asset.isLoading) return <Loading />;
  if (asset.error) return <ErrorBox error={asset.error} />;
  const a = asset.data!;
  const latest = preds.data?.items[0];
  const result: PredictResult | undefined = predict.data;
  const activeAlert = alerts.data?.items[0];
  const supported = a.sensor_schema === "cmapss_fd001_v1";

  return (
    <div className="space-y-5">
      <PageHeader
        title={`${a.asset_tag} · ${a.name}`}
        subtitle={
          <span className="flex flex-wrap items-center gap-2">
            <StatusBadge status={a.status} /> {a.type_name} · {a.facility_name} · S/N {a.serial_number}
          </span>
        }
        actions={
          <>
            {can(user, "work_orders.create") && a.status !== "ARCHIVED" && (
              <Button variant="secondary" onClick={() => setCreatingWo(true)}>
                Create work order
              </Button>
            )}
            {can(user, "assets.write") && a.status !== "ARCHIVED" && (
              <>
                <Button variant="secondary" onClick={() => setEditing(true)}>
                  Edit
                </Button>
                <Button variant="ghost" onClick={() => setArchiving(true)}>
                  Archive
                </Button>
              </>
            )}
          </>
        }
      />
      {"dataset" in a.provenance && a.provenance.dataset !== "none" && (
        <p className="text-xs text-slate-500">
          Telemetry source: {String(a.provenance.dataset)} {a.provenance.unit ? `test engine ${String(a.provenance.unit)}` : ""} (public simulated benchmark, replayed as live data).
        </p>
      )}

      <div className="grid gap-4 lg:grid-cols-3">
        <Card
          title="Latest prediction"
          actions={
            supported &&
            can(user, "predictions.read") && (
              <Button size="sm" variant="secondary" loading={predict.isPending} onClick={() => predict.mutate()}>
                Run now
              </Button>
            )
          }
        >
          {!supported ? (
            <EmptyState title="No compatible time-series model">This equipment type has no C-MAPSS-style telemetry schema.</EmptyState>
          ) : (
            <div className="space-y-3">
              <ErrorBox error={predict.error} />
              {result || latest ? (
                <>
                  <div className="flex items-center justify-between">
                    <RiskBadge level={result?.risk_level ?? latest?.risk_level} />
                    <span className="text-xs text-slate-500">cycle {result?.operating_cycle ?? latest?.cycle}</span>
                  </div>
                  <dl className="grid grid-cols-2 gap-3">
                    <div>
                      <dt className="text-xs text-slate-500">Failure within 30 cycles</dt>
                      <dd className="text-2xl font-semibold tabular-nums">{fmtPct(result?.failure_probability ?? latest?.probability, 1)}</dd>
                    </div>
                    <div>
                      <dt className="text-xs text-slate-500">Remaining useful life</dt>
                      <dd className="text-2xl font-semibold tabular-nums">
                        {fmtNum(result?.remaining_useful_life_cycles ?? latest?.predicted_rul_cycles)} <span className="text-sm font-normal text-slate-500">cycles</span>
                      </dd>
                    </div>
                  </dl>
                  {result && <p className="rounded-md bg-slate-50 px-3 py-2 text-sm text-slate-700">{result.recommended_action}</p>}
                  <p className="text-[11px] text-slate-500">
                    Models {result?.failure_model_version ?? latest?.failure_model_version} / {result?.rul_model_version ?? latest?.rul_model_version}
                    {result && ` · ${result.model_latency_ms} ms`}
                  </p>
                  <div>
                    <h3 className="mb-1.5 text-xs font-semibold uppercase tracking-wide text-slate-500">Why</h3>
                    <Explanation items={result?.explanation ?? latest?.explanation} />
                  </div>
                </>
              ) : (
                <EmptyState title="No prediction yet" />
              )}
            </div>
          )}
        </Card>
        <Card title="Risk over time" className="lg:col-span-2">
          <RiskChart equipmentId={a.id} />
        </Card>
      </div>

      {supported && (
        <Card
          title="Sensor telemetry"
          actions={
            <label className="flex items-center gap-2 text-xs text-slate-600">
              <span className="sr-only">Add sensor</span>
              <select
                className="rounded-md border-0 py-1 text-xs ring-1 ring-slate-300"
                value=""
                onChange={(e) => e.target.value && setSelected((s) => (s.includes(e.target.value) ? s : [...s, e.target.value].slice(-4)))}
              >
                <option value="">Add sensor…</option>
                {Object.entries(SENSORS).map(([k, v]) => (
                  <option key={k} value={k}>
                    {k} · {v}
                  </option>
                ))}
              </select>
            </label>
          }
        >
          <div className="mb-2 flex flex-wrap gap-1.5">
            {selected.map((s) => (
              <button key={s} onClick={() => setSelected((cur) => cur.filter((x) => x !== s))} className="rounded-full bg-slate-100 px-2 py-0.5 text-xs text-slate-700 hover:bg-slate-200" aria-label={`Remove ${s}`}>
                {s} · {SENSORS[s]} ✕
              </button>
            ))}
          </div>
          <SensorChart equipmentId={a.id} selected={selected} />
        </Card>
      )}

      <Card padded={false}>
        <div className="px-4 pt-2">
          <Tabs
            value={tab}
            onChange={setTab}
            items={[
              { value: "work_orders", label: "Work orders" },
              { value: "maintenance", label: "Maintenance log" },
              { value: "failures", label: "Failures" },
            ]}
          />
        </div>
        {history.isLoading ? (
          <Loading />
        ) : (
          <div className="overflow-x-auto">
            {tab === "work_orders" &&
              (history.data?.work_orders.length ? (
                <table className="w-full">
                  <thead className="bg-slate-50">
                    <tr>
                      <th className={th}>Order</th>
                      <th className={th}>Status</th>
                      <th className={th}>Priority</th>
                      <th className={th}>Assignee</th>
                      <th className={th}>Created</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-100">
                    {history.data.work_orders.map((w) => (
                      <tr key={w.id}>
                        <td className={td}>
                          <Link className="text-blue-800 hover:underline" to={`/work-orders/${w.id}`}>
                            #{w.number} {w.title}
                          </Link>
                        </td>
                        <td className={td}>
                          <StatusBadge status={w.status} />
                        </td>
                        <td className={td}>
                          <PriorityBadge priority={w.priority} />
                        </td>
                        <td className={td}>{w.assignee ?? "—"}</td>
                        <td className={td}>{fmtDate(w.created_at)}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              ) : (
                <div className="p-4">
                  <EmptyState title="No work orders for this asset" />
                </div>
              ))}
            {tab === "maintenance" &&
              (history.data?.maintenance.length ? (
                <table className="w-full">
                  <thead className="bg-slate-50">
                    <tr>
                      <th className={th}>Finished</th>
                      <th className={th}>Type</th>
                      <th className={`${th} text-right`}>Hours</th>
                      <th className={`${th} text-right`}>Cost</th>
                      <th className={th}>Notes</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-100">
                    {history.data.maintenance.map((m) => (
                      <tr key={m.id}>
                        <td className={td}>{fmtDate(m.actual_end)}</td>
                        <td className={td}>
                          {m.maintenance_type.toLowerCase()}
                          {m.provenance === "synthetic" && <span className="ml-1 text-[10px] uppercase text-slate-400">synthetic</span>}
                        </td>
                        <td className={`${td} text-right tabular-nums`}>{fmtNum(m.labor_hours, 1)}</td>
                        <td className={`${td} text-right tabular-nums`}>{fmtMoney(m.labor_cost + m.parts_cost)}</td>
                        <td className={td}>{m.notes}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              ) : (
                <div className="p-4">
                  <EmptyState title="No maintenance recorded" />
                </div>
              ))}
            {tab === "failures" &&
              (history.data?.failures.length ? (
                <table className="w-full">
                  <thead className="bg-slate-50">
                    <tr>
                      <th className={th}>Occurred</th>
                      <th className={th}>Failure type</th>
                      <th className={`${th} text-right`}>Downtime (h)</th>
                      <th className={th}>Source</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-100">
                    {history.data.failures.map((f) => (
                      <tr key={f.id}>
                        <td className={td}>{fmtDate(f.occurred_at)}</td>
                        <td className={td}>{f.failure_type}</td>
                        <td className={`${td} text-right tabular-nums`}>{fmtNum(f.downtime_hours, 1)}</td>
                        <td className={td}>{f.provenance}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              ) : (
                <div className="p-4">
                  <EmptyState title="No failures recorded" />
                </div>
              ))}
          </div>
        )}
      </Card>

      {editing && <EditAssetModal asset={a} open={editing} onClose={() => setEditing(false)} />}
      {creatingWo && <CreateWorkOrderModal
        open={creatingWo}
        onClose={() => setCreatingWo(false)}
        equipmentId={a.id}
        assetTag={a.asset_tag}
        alertId={activeAlert?.id}
        defaultPriority={activeAlert?.severity === "CRITICAL" ? "CRITICAL" : activeAlert ? "HIGH" : "MEDIUM"}
        defaultReason={activeAlert ? activeAlert.message : ""}
      />}
      <Modal
        open={archiving}
        onClose={() => setArchiving(false)}
        title={`Archive ${a.asset_tag}?`}
        footer={
          <>
            <Button variant="secondary" onClick={() => setArchiving(false)}>
              Keep asset
            </Button>
            <Button variant="danger" loading={archive.isPending} onClick={() => archive.mutate(undefined, { onSuccess: () => setArchiving(false) })}>
              Archive
            </Button>
          </>
        }
      >
        <p className="text-sm text-slate-600">Archived assets stay in history and reports but no longer accept telemetry or work orders. Open work orders must be closed first.</p>
        <ErrorBox error={archive.error} />
      </Modal>
    </div>
  );
}
