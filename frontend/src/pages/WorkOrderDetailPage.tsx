import { useMemo, useState, type FormEvent } from "react";
import { Link, useParams } from "react-router-dom";
import { ApiError, api } from "../api/client";
import type { Part, WorkOrder } from "../api/types";
import { Button, Card, EmptyState, ErrorBox, Input, Loading, Modal, PageHeader, PriorityBadge, Select, StatusBadge, Textarea, td, th } from "../components/ui";
import { keys, useApiMutation, useParts, useTechnicians, useWorkOrder } from "../hooks/queries";
import { fmtDate, fmtMoney, fromLocalInput, newIdempotencyKey, titleCase, toLocalInput } from "../lib/format";
import { can, transitionLabel } from "../lib/permissions";
import { useAppSelector } from "../store";

type Transition = { to: string; override: boolean };

const DESCRIBE: Record<string, string> = {
  APPROVED: "Approve this work so it can be scheduled with a technician.",
  ASSIGNED: "Book a technician. Their schedule may not overlap with another booking.",
  IN_PROGRESS: "Start the work now. The asset is marked under maintenance.",
  UNDER_REVIEW: "Submit the repair for manager review.",
  COMPLETED: "Close the work order. Outstanding part reservations are released and the linked alert is resolved.",
  CANCELLED: "Cancel the work order. Bookings and part reservations are released.",
};

function TransitionForm({ wo, transition, onDone }: { wo: WorkOrder; transition: Transition; onDone: () => void }) {
  const tech = useTechnicians(transition.to === "ASSIGNED" ? wo.facility_id : undefined);
  const tomorrow9 = useMemo(() => {
    const d = new Date();
    d.setDate(d.getDate() + 1);
    d.setHours(9, 0, 0, 0);
    return d;
  }, []);
  const [f, setF] = useState({
    reason: "",
    override_reason: "",
    assignee_id: wo.assignee_id ?? "",
    scheduled_start: toLocalInput(tomorrow9),
    scheduled_end: toLocalInput(new Date(tomorrow9.getTime() + 4 * 3600_000)),
    repair_notes: "",
    // Default to the recorded start; if work began under a minute ago, suggest a one-hour window ending now.
    actual_start: toLocalInput(wo.started_at && Date.now() - Date.parse(wo.started_at) >= 60_000 ? wo.started_at : new Date(Date.now() - 3600_000)),
    actual_end: toLocalInput(new Date()),
    labor_hours: "2",
    maintenance_type: wo.alert_id ? "PREDICTIVE" : "CORRECTIVE",
    review_notes: "",
    failure_found: false,
    failure_type: "",
    downtime_hours: "",
  });
  const to = transition.to;
  const mutation = useApiMutation(
    () => {
      const body: Record<string, unknown> = { to_status: to, version: wo.version };
      if (f.reason) body.reason = f.reason;
      if (transition.override) body.override_reason = f.override_reason;
      if (to === "ASSIGNED") Object.assign(body, { assignee_id: f.assignee_id, scheduled_start: fromLocalInput(f.scheduled_start), scheduled_end: fromLocalInput(f.scheduled_end) });
      if (to === "UNDER_REVIEW")
        Object.assign(body, { repair_notes: f.repair_notes, actual_start: fromLocalInput(f.actual_start), actual_end: fromLocalInput(f.actual_end), labor_hours: Number(f.labor_hours), maintenance_type: f.maintenance_type });
      if (to === "COMPLETED") {
        body.review_notes = f.review_notes || null;
        if (f.failure_found) Object.assign(body, { failure_found: true, failure_type: f.failure_type, downtime_hours: Number(f.downtime_hours) });
      }
      return api<WorkOrder>(`/work-orders/${wo.id}/transition`, { method: "POST", body });
    },
    [keys.workOrders, keys.schedule, keys.equipment, keys.alerts, keys.analytics, keys.parts],
  );
  const err = mutation.error instanceof ApiError ? mutation.error : null;
  const needsReason = to === "CANCELLED" || (wo.status === "UNDER_REVIEW" && to === "IN_PROGRESS");
  const submit = (e: FormEvent) => {
    e.preventDefault();
    mutation.mutate(undefined, { onSuccess: onDone });
  };
  const set = (k: keyof typeof f) => (e: { target: { value: string } }) => setF((cur) => ({ ...cur, [k]: e.target.value }));

  return (
    <form id="transition-form" onSubmit={submit} className="space-y-3">
      <p className="text-sm text-slate-600">{wo.status === "UNDER_REVIEW" && to === "IN_PROGRESS" ? "Send the work back to the technician." : DESCRIBE[to]}</p>
      {err?.code === "SCHEDULE_CONFLICT" ? (
        <p role="alert" className="rounded-md border border-amber-300 bg-amber-50 px-3 py-2 text-sm text-amber-900">
          Scheduling conflict: this technician already has a booking that overlaps the selected time. Choose another slot or technician.
        </p>
      ) : err?.code === "STALE_VERSION" ? (
        <p role="alert" className="rounded-md border border-amber-300 bg-amber-50 px-3 py-2 text-sm text-amber-900">
          Someone else updated this work order. Close this dialog to load the latest version.
        </p>
      ) : (
        <ErrorBox error={mutation.error} />
      )}
      {transition.override && (
        <Textarea label="Override reason (audited)" required minLength={5} value={f.override_reason} onChange={set("override_reason")} hint="Admins may act on technician steps only with an explicit reason." />
      )}
      {to === "ASSIGNED" && (
        <>
          <Select label="Technician" required value={f.assignee_id} onChange={set("assignee_id")}>
            <option value="">Select a technician…</option>
            {(tech.data ?? []).map((t) => (
              <option key={t.id} value={t.id}>
                {t.full_name}
              </option>
            ))}
          </Select>
          <div className="grid grid-cols-2 gap-3">
            <Input label="Start" type="datetime-local" required value={f.scheduled_start} onChange={set("scheduled_start")} />
            <Input label="End" type="datetime-local" required value={f.scheduled_end} onChange={set("scheduled_end")} />
          </div>
        </>
      )}
      {to === "UNDER_REVIEW" && (
        <>
          <Textarea label="Repair notes" required value={f.repair_notes} onChange={set("repair_notes")} />
          <div className="grid grid-cols-2 gap-3">
            <Input label="Work started" type="datetime-local" required value={f.actual_start} onChange={set("actual_start")} />
            <Input label="Work finished" type="datetime-local" required value={f.actual_end} onChange={set("actual_end")} />
            <Input label="Labor hours" type="number" min="0.1" step="0.1" max="200" required value={f.labor_hours} onChange={set("labor_hours")} />
            <Select label="Maintenance type" value={f.maintenance_type} onChange={set("maintenance_type")}>
              <option value="PREDICTIVE">Predictive</option>
              <option value="PREVENTIVE">Preventive</option>
              <option value="CORRECTIVE">Corrective</option>
            </Select>
          </div>
        </>
      )}
      {to === "COMPLETED" && (
        <>
          <Textarea label="Review notes" value={f.review_notes} onChange={set("review_notes")} />
          <label className="flex items-center gap-2 text-sm">
            <input type="checkbox" checked={f.failure_found} onChange={(e) => setF({ ...f, failure_found: e.target.checked })} /> A failure occurred (record unplanned downtime)
          </label>
          {f.failure_found && (
            <div className="grid grid-cols-2 gap-3">
              <Input label="Failure type" required value={f.failure_type} onChange={set("failure_type")} />
              <Input label="Downtime hours" type="number" min="0" step="0.5" required value={f.downtime_hours} onChange={set("downtime_hours")} />
            </div>
          )}
        </>
      )}
      {needsReason && <Textarea label={to === "CANCELLED" ? "Cancellation reason" : "What needs to be redone?"} required value={f.reason} onChange={set("reason")} />}
      <div className="flex justify-end gap-2 pt-1">
        <Button variant="secondary" type="button" onClick={onDone}>
          Close
        </Button>
        <Button type="submit" variant={to === "CANCELLED" ? "danger" : "primary"} loading={mutation.isPending}>
          {transitionLabel(wo.status, to)}
        </Button>
      </div>
    </form>
  );
}

function PartsPanel({ wo }: { wo: WorkOrder }) {
  const user = useAppSelector((s) => s.auth.user);
  const parts = useParts({ facility_id: wo.facility_id, limit: 200 });
  const [partId, setPartId] = useState("");
  const [qty, setQty] = useState("1");
  const tx = useApiMutation(
    (v: { part: string; action: string; quantity: number }) =>
      api(`/parts/${v.part}/transactions`, { method: "POST", body: { action: v.action, quantity: v.quantity, work_order_id: wo.id, idempotency_key: newIdempotencyKey() } }),
    [keys.workOrders, keys.parts],
  );
  const open = ["APPROVED", "ASSIGNED", "IN_PROGRESS", "UNDER_REVIEW"].includes(wo.status);
  const byId = new Map((parts.data?.items ?? []).map((p: Part) => [p.id, p]));
  return (
    <Card title="Parts">
      <ErrorBox error={tx.error} className="mb-3" />
      {wo.parts?.length ? (
        <table className="mb-3 w-full">
          <thead className="bg-slate-50">
            <tr>
              <th className={th}>Part</th>
              <th className={`${th} text-right`}>Reserved</th>
              <th className={`${th} text-right`}>Used</th>
              <th className={`${th} text-right`}>Outstanding</th>
              <th className={th} />
            </tr>
          </thead>
          <tbody className="divide-y divide-slate-100">
            {wo.parts.map((p) => {
              const outstanding = p.reserved - p.consumed - p.released;
              return (
                <tr key={p.part_id}>
                  <td className={td}>
                    {p.name} <span className="text-xs text-slate-500">{p.sku}</span>
                  </td>
                  <td className={`${td} text-right tabular-nums`}>{p.reserved}</td>
                  <td className={`${td} text-right tabular-nums`}>{p.consumed}</td>
                  <td className={`${td} text-right tabular-nums`}>{outstanding}</td>
                  <td className={`${td} space-x-1 text-right`}>
                    {outstanding > 0 && wo.status === "IN_PROGRESS" && can(user, "parts.consume") && (
                      <Button size="sm" variant="secondary" onClick={() => tx.mutate({ part: p.part_id, action: "CONSUME", quantity: 1 })}>
                        Use 1
                      </Button>
                    )}
                    {outstanding > 0 && can(user, "parts.release") && (
                      <Button size="sm" variant="ghost" onClick={() => tx.mutate({ part: p.part_id, action: "RELEASE", quantity: outstanding })}>
                        Release
                      </Button>
                    )}
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      ) : (
        <p className="mb-3 text-sm text-slate-500">No parts reserved.</p>
      )}
      {open && can(user, "parts.reserve") && (
        <form
          className="grid grid-cols-[1fr_5rem_auto] items-end gap-2"
          onSubmit={(e) => {
            e.preventDefault();
            tx.mutate({ part: partId, action: "RESERVE", quantity: Number(qty) }, { onSuccess: () => setQty("1") });
          }}
        >
          <Select label="Reserve part" required value={partId} onChange={(e) => setPartId(e.target.value)}>
            <option value="">Select…</option>
            {(parts.data?.items ?? []).map((p) => (
              <option key={p.id} value={p.id} disabled={p.quantity_available <= 0}>
                {p.sku} · {p.name} ({p.quantity_available} available)
              </option>
            ))}
          </Select>
          <Input label="Qty" type="number" min="1" max={byId.get(partId)?.quantity_available ?? 1} required value={qty} onChange={(e) => setQty(e.target.value)} />
          <Button type="submit" loading={tx.isPending}>
            Reserve
          </Button>
        </form>
      )}
    </Card>
  );
}

export function WorkOrderDetailPage() {
  const { id } = useParams();
  const wo = useWorkOrder(id);
  const [active, setActive] = useState<Transition | null>(null);

  if (wo.isLoading) return <Loading />;
  if (wo.error) return <ErrorBox error={wo.error} />;
  const w = wo.data!;
  const actions: Transition[] = w.allowed_transitions.map((t) => (t.startsWith("override:") ? { to: t.slice(9), override: true } : { to: t, override: false }));
  const partsCost = w.parts?.reduce((s, p) => s + p.consumed * p.unit_cost, 0) ?? 0;

  return (
    <div className="space-y-5">
      <PageHeader
        title={`#${w.number} ${w.title}`}
        subtitle={
          <span className="flex flex-wrap items-center gap-2">
            <StatusBadge status={w.status} /> <PriorityBadge priority={w.priority} />
            <Link to={`/assets/${w.equipment_id}`} className="text-blue-700 hover:underline">
              {w.asset_tag} · {w.equipment_name}
            </Link>
          </span>
        }
        actions={actions.map((a) => (
          <Button key={`${a.to}-${a.override}`} variant={a.to === "CANCELLED" ? "ghost" : a.override ? "secondary" : "primary"} onClick={() => setActive(a)}>
            {a.override ? `Override: ${transitionLabel(w.status, a.to)}` : transitionLabel(w.status, a.to)}
          </Button>
        ))}
      />
      <div className="grid gap-4 lg:grid-cols-3">
        <div className="space-y-4 lg:col-span-2">
          <Card title="Details">
            <dl className="grid gap-x-6 gap-y-3 text-sm sm:grid-cols-2">
              <div>
                <dt className="text-xs text-slate-500">Reason</dt>
                <dd>{w.reason}</dd>
              </div>
              <div>
                <dt className="text-xs text-slate-500">Assignee</dt>
                <dd>{w.assignee_name ?? "Unassigned"}</dd>
              </div>
              <div>
                <dt className="text-xs text-slate-500">Due</dt>
                <dd>{fmtDate(w.due_at)}</dd>
              </div>
              <div>
                <dt className="text-xs text-slate-500">Linked alert</dt>
                <dd>{w.alert_id ? "Yes (resolved on close)" : "No"}</dd>
              </div>
              {w.description && (
                <div className="sm:col-span-2">
                  <dt className="text-xs text-slate-500">Description</dt>
                  <dd className="whitespace-pre-wrap">{w.description}</dd>
                </div>
              )}
              {w.repair_notes && (
                <div className="sm:col-span-2">
                  <dt className="text-xs text-slate-500">Repair notes</dt>
                  <dd className="whitespace-pre-wrap">{w.repair_notes}</dd>
                </div>
              )}
              {w.review_notes && (
                <div className="sm:col-span-2">
                  <dt className="text-xs text-slate-500">Review notes</dt>
                  <dd className="whitespace-pre-wrap">{w.review_notes}</dd>
                </div>
              )}
              {w.cancel_reason && (
                <div className="sm:col-span-2">
                  <dt className="text-xs text-slate-500">Cancellation reason</dt>
                  <dd>{w.cancel_reason}</dd>
                </div>
              )}
            </dl>
          </Card>
          <PartsPanel wo={w} />
          {partsCost > 0 && <p className="text-xs text-slate-500">Parts used so far: {fmtMoney(partsCost)}</p>}
        </div>
        <div className="space-y-4">
          <Card title="Schedule">
            {w.schedule?.length ? (
              <ul className="space-y-2 text-sm">
                {w.schedule.map((s) => (
                  <li key={s.id} className={s.status === "CANCELLED" ? "text-slate-400 line-through" : ""}>
                    {s.technician_name}: {fmtDate(s.start_at)} → {new Date(s.end_at).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" })}
                    <span className="ml-1 text-xs text-slate-500">({s.status.toLowerCase()})</span>
                  </li>
                ))}
              </ul>
            ) : (
              <EmptyState title="Not scheduled" />
            )}
          </Card>
          <Card title="History">
            <ol className="relative space-y-3 border-l border-slate-200 pl-4">
              {w.history?.map((h, i) => (
                <li key={i} className="text-sm">
                  <span className="absolute -left-1.5 mt-1.5 size-3 rounded-full border-2 border-white bg-blue-600" />
                  <p className="font-medium text-slate-800">{titleCase(h.new_status)}</p>
                  <p className="text-xs text-slate-500">
                    {h.actor ?? "system"} · {fmtDate(h.created_at)}
                  </p>
                  {h.reason && <p className="text-xs text-slate-600">“{h.reason}”</p>}
                </li>
              ))}
            </ol>
          </Card>
        </div>
      </div>
      <Modal open={active !== null} onClose={() => setActive(null)} title={active ? (active.override ? `Override: ${transitionLabel(w.status, active.to)}` : transitionLabel(w.status, active.to)) : ""}>
        {active && <TransitionForm wo={w} transition={active} onDone={() => setActive(null)} />}
      </Modal>
    </div>
  );
}
