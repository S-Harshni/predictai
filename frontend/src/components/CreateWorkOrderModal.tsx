import { useMemo, useState, type FormEvent } from "react";
import { useNavigate } from "react-router-dom";
import { api } from "../api/client";
import type { Priority, WorkOrder } from "../api/types";
import { keys, useApiMutation } from "../hooks/queries";
import { fromLocalInput, newIdempotencyKey } from "../lib/format";
import { Button, ErrorBox, Input, Modal, Select, Textarea } from "./ui";

export function CreateWorkOrderModal({
  open,
  onClose,
  equipmentId,
  assetTag,
  alertId,
  defaultPriority = "MEDIUM",
  defaultReason = "",
}: {
  open: boolean;
  onClose: () => void;
  equipmentId: string;
  assetTag: string;
  alertId?: string | null;
  defaultPriority?: Priority;
  defaultReason?: string;
}) {
  const navigate = useNavigate();
  // One key per opened form: a double-click or retry cannot create two orders.
  const idempotencyKey = useMemo(() => (open ? newIdempotencyKey() : ""), [open]);
  const [form, setForm] = useState({ title: "", description: "", reason: defaultReason, priority: defaultPriority as Priority, due_at: "" });
  const create = useApiMutation(
    () =>
      api<WorkOrder>("/work-orders", {
        method: "POST",
        headers: { "Idempotency-Key": idempotencyKey },
        body: { equipment_id: equipmentId, alert_id: alertId ?? null, ...form, due_at: form.due_at ? fromLocalInput(form.due_at) : null },
      }),
    [keys.workOrders, keys.alerts, keys.equipment, keys.analytics],
  );
  const submit = (e: FormEvent) => {
    e.preventDefault();
    create.mutate(undefined, {
      onSuccess: (wo) => {
        onClose();
        navigate(`/work-orders/${wo.id}`);
      },
    });
  };
  return (
    <Modal
      open={open}
      onClose={onClose}
      title={`New work order · ${assetTag}`}
      footer={
        <>
          <Button variant="secondary" onClick={onClose}>
            Cancel
          </Button>
          <Button type="submit" form="create-wo" loading={create.isPending}>
            Create work order
          </Button>
        </>
      }
    >
      <form id="create-wo" onSubmit={submit} className="space-y-3">
        <ErrorBox error={create.error} />
        {alertId && <p className="rounded-md bg-amber-50 px-3 py-2 text-xs text-amber-800">Linked to the active alert; the alert is acknowledged and resolves when this order is closed.</p>}
        <Input label="Title" required minLength={3} maxLength={200} value={form.title} onChange={(e) => setForm({ ...form, title: e.target.value })} />
        <Textarea label="Reason" required minLength={3} value={form.reason} onChange={(e) => setForm({ ...form, reason: e.target.value })} />
        <Textarea label="Description" value={form.description} onChange={(e) => setForm({ ...form, description: e.target.value })} />
        <div className="grid grid-cols-2 gap-3">
          <Select label="Priority" value={form.priority} onChange={(e) => setForm({ ...form, priority: e.target.value as Priority })}>
            {["LOW", "MEDIUM", "HIGH", "CRITICAL"].map((p) => (
              <option key={p} value={p}>
                {p.charAt(0) + p.slice(1).toLowerCase()}
              </option>
            ))}
          </Select>
          <Input label="Due" type="datetime-local" value={form.due_at} onChange={(e) => setForm({ ...form, due_at: e.target.value })} />
        </div>
      </form>
    </Modal>
  );
}
