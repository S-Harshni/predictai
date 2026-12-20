import { useState } from "react";
import { api } from "../api/client";
import type { Part } from "../api/types";
import { Badge, Button, Card, EmptyState, ErrorBox, Input, Loading, Modal, PageHeader, Pagination, Select, td, th } from "../components/ui";
import { keys, useApiMutation, useFacilities, useParts } from "../hooks/queries";
import { fmtMoney, fmtRelative, newIdempotencyKey } from "../lib/format";
import { can } from "../lib/permissions";
import { useAppSelector } from "../store";

const LIMIT = 25;

export function PartsPage() {
  const user = useAppSelector((s) => s.auth.user);
  const facilities = useFacilities();
  const [facility, setFacility] = useState("");
  const [q, setQ] = useState("");
  const [lowOnly, setLowOnly] = useState(false);
  const [offset, setOffset] = useState(0);
  const [restocking, setRestocking] = useState<Part | null>(null);
  const [qty, setQty] = useState("5");
  const list = useParts({ facility_id: facility || undefined, q: q || undefined, low_stock: lowOnly || undefined, limit: LIMIT, offset });
  const restock = useApiMutation(
    (v: { part: Part; quantity: number }) => api(`/parts/${v.part.id}/transactions`, { method: "POST", body: { action: "RESTOCK", quantity: v.quantity, idempotency_key: newIdempotencyKey() } }),
    [keys.parts, keys.analytics],
  );
  const facilityName = (id: string) => facilities.data?.find((f) => f.id === id)?.name ?? "";

  return (
    <div>
      <PageHeader title="Spare parts" subtitle="Availability = on hand − reserved. Reservations are made from a work order; stock never goes negative." />
      <Card padded={false}>
        <div className="grid gap-3 border-b border-slate-100 p-4 sm:grid-cols-4">
          <Input label="Search" placeholder="SKU or name" value={q} onChange={(e) => (setQ(e.target.value), setOffset(0))} />
          <Select label="Facility" value={facility} onChange={(e) => (setFacility(e.target.value), setOffset(0))}>
            <option value="">All facilities</option>
            {(facilities.data ?? []).map((f) => (
              <option key={f.id} value={f.id}>
                {f.name}
              </option>
            ))}
          </Select>
          <label className="flex items-end gap-2 pb-2 text-sm text-slate-700">
            <input type="checkbox" checked={lowOnly} onChange={(e) => (setLowOnly(e.target.checked), setOffset(0))} /> At or below reorder level
          </label>
        </div>
        {list.isLoading ? (
          <Loading />
        ) : list.error ? (
          <ErrorBox error={list.error} className="m-4" />
        ) : list.data?.items.length ? (
          <div className="overflow-x-auto">
            <table className="w-full">
              <thead className="bg-slate-50">
                <tr>
                  <th className={th}>Part</th>
                  <th className={th}>Facility</th>
                  <th className={`${th} text-right`}>On hand</th>
                  <th className={`${th} text-right`}>Reserved</th>
                  <th className={`${th} text-right`}>Available</th>
                  <th className={`${th} text-right`}>Unit cost</th>
                  <th className={th}>Updated</th>
                  <th className={th} />
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {list.data.items.map((p) => (
                  <tr key={p.id}>
                    <td className={`${td} min-w-52`}>
                      <span className="font-medium">{p.name}</span>
                      <div className="font-mono text-[11px] text-slate-500">{p.sku}</div>
                    </td>
                    <td className={td}>{facilityName(p.facility_id)}</td>
                    <td className={`${td} text-right tabular-nums`}>{p.quantity_on_hand}</td>
                    <td className={`${td} text-right tabular-nums`}>{p.quantity_reserved}</td>
                    <td className={`${td} text-right tabular-nums`}>
                      {p.quantity_available} {p.below_reorder && <Badge className="ml-1 bg-amber-50 text-amber-800 ring-amber-600/20">reorder</Badge>}
                    </td>
                    <td className={`${td} text-right tabular-nums`}>{fmtMoney(p.unit_cost)}</td>
                    <td className={`${td} whitespace-nowrap`}>{fmtRelative(p.updated_at)}</td>
                    <td className={`${td} text-right`}>
                      {can(user, "parts.restock") && (
                        <Button size="sm" variant="secondary" onClick={() => setRestocking(p)}>
                          Restock
                        </Button>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        ) : (
          <div className="p-4">
            <EmptyState title="No parts found" />
          </div>
        )}
        {list.data && <Pagination total={list.data.total} limit={LIMIT} offset={offset} onChange={setOffset} />}
      </Card>
      <Modal
        open={restocking !== null}
        onClose={() => setRestocking(null)}
        title={`Restock ${restocking?.sku ?? ""}`}
        footer={
          <>
            <Button variant="secondary" onClick={() => setRestocking(null)}>
              Cancel
            </Button>
            <Button loading={restock.isPending} onClick={() => restocking && restock.mutate({ part: restocking, quantity: Number(qty) }, { onSuccess: () => setRestocking(null) })}>
              Add stock
            </Button>
          </>
        }
      >
        <ErrorBox error={restock.error} />
        <Input label="Quantity received" type="number" min="1" value={qty} onChange={(e) => setQty(e.target.value)} />
      </Modal>
    </div>
  );
}
