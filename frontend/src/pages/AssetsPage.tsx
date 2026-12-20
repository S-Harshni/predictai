import { useState, type FormEvent } from "react";
import { Link, useNavigate, useSearchParams } from "react-router-dom";
import { api } from "../api/client";
import type { Equipment } from "../api/types";
import { Button, Card, EmptyState, ErrorBox, Input, Loading, Modal, PageHeader, Pagination, RiskBadge, Select, StatusBadge, td, th } from "../components/ui";
import { keys, useApiMutation, useEquipmentList, useEquipmentTypes, useFacilities } from "../hooks/queries";
import { fmtDate, fmtNum, fmtPct, fromLocalInput } from "../lib/format";
import { can } from "../lib/permissions";
import { useAppSelector } from "../store";

const LIMIT = 20;

function CreateAssetModal({ open, onClose }: { open: boolean; onClose: () => void }) {
  const facilities = useFacilities();
  const types = useEquipmentTypes();
  const navigate = useNavigate();
  const user = useAppSelector((s) => s.auth.user);
  const [form, setForm] = useState({ facility_id: "", type_id: "", asset_tag: "", serial_number: "", name: "", installed_at: "" });
  const create = useApiMutation(
    (body: typeof form) => api<Equipment>("/equipment", { method: "POST", body: { ...body, installed_at: body.installed_at ? fromLocalInput(body.installed_at) : null } }),
    [keys.equipment, keys.analytics],
  );
  const manageable = (facilities.data ?? []).filter((f) => user?.facilities.some((uf) => uf.id === f.id));
  const submit = (e: FormEvent) => {
    e.preventDefault();
    create.mutate(form, {
      onSuccess: (eq) => {
        onClose();
        navigate(`/assets/${eq.id}`);
      },
    });
  };
  const set = (k: keyof typeof form) => (e: { target: { value: string } }) => setForm((f) => ({ ...f, [k]: e.target.value }));
  return (
    <Modal
      open={open}
      title="Register asset"
      onClose={onClose}
      footer={
        <>
          <Button variant="secondary" onClick={onClose}>
            Cancel
          </Button>
          <Button type="submit" form="create-asset" loading={create.isPending}>
            Create asset
          </Button>
        </>
      }
    >
      <form id="create-asset" onSubmit={submit} className="grid grid-cols-2 gap-3">
        <div className="col-span-2">
          <ErrorBox error={create.error} />
        </div>
        <Select label="Facility" required value={form.facility_id} onChange={set("facility_id")}>
          <option value="">Select…</option>
          {manageable.map((f) => (
            <option key={f.id} value={f.id}>
              {f.name}
            </option>
          ))}
        </Select>
        <Select label="Equipment type" required value={form.type_id} onChange={set("type_id")}>
          <option value="">Select…</option>
          {(types.data ?? []).map((t) => (
            <option key={t.id} value={t.id}>
              {t.name}
            </option>
          ))}
        </Select>
        <Input label="Asset tag" required placeholder="EQ-201" pattern="[A-Za-z0-9][A-Za-z0-9_-]*" minLength={2} maxLength={32} value={form.asset_tag} onChange={set("asset_tag")} />
        <Input label="Serial number" required maxLength={64} value={form.serial_number} onChange={set("serial_number")} />
        <div className="col-span-2">
          <Input label="Name" required minLength={2} maxLength={160} value={form.name} onChange={set("name")} />
        </div>
        <Input label="Installed" type="datetime-local" value={form.installed_at} onChange={set("installed_at")} />
      </form>
    </Modal>
  );
}

export function AssetsPage() {
  const user = useAppSelector((s) => s.auth.user);
  const [params, setParams] = useSearchParams();
  const [creating, setCreating] = useState(false);
  const facilities = useFacilities();
  const query = {
    q: params.get("q") ?? undefined,
    facility_id: params.get("facility_id") ?? undefined,
    status: params.get("status") ?? undefined,
    risk_level: params.get("risk_level") ?? undefined,
    include_archived: params.get("status") === "ARCHIVED" || undefined,
    limit: LIMIT,
    offset: Number(params.get("offset") ?? 0),
  };
  const list = useEquipmentList(query);
  const update = (k: string, v: string) => {
    const next = new URLSearchParams(params);
    if (v) next.set(k, v);
    else next.delete(k);
    if (k !== "offset") next.delete("offset");
    setParams(next, { replace: true });
  };

  return (
    <div>
      <PageHeader
        title="Assets"
        subtitle="Equipment registry with the latest prediction for each asset."
        actions={can(user, "assets.write") && <Button onClick={() => setCreating(true)}>Register asset</Button>}
      />
      <Card padded={false}>
        <div className="grid gap-3 border-b border-slate-100 p-4 sm:grid-cols-4">
          <Input label="Search" placeholder="Tag, name or serial" defaultValue={query.q} onChange={(e) => update("q", e.target.value)} />
          <Select label="Facility" value={query.facility_id ?? ""} onChange={(e) => update("facility_id", e.target.value)}>
            <option value="">All facilities</option>
            {(facilities.data ?? []).map((f) => (
              <option key={f.id} value={f.id}>
                {f.name}
              </option>
            ))}
          </Select>
          <Select label="Status" value={query.status ?? ""} onChange={(e) => update("status", e.target.value)}>
            <option value="">Active (not archived)</option>
            <option value="ACTIVE">Active</option>
            <option value="UNDER_MAINTENANCE">Under maintenance</option>
            <option value="OUT_OF_SERVICE">Out of service</option>
            <option value="ARCHIVED">Archived</option>
          </Select>
          <Select label="Risk" value={query.risk_level ?? ""} onChange={(e) => update("risk_level", e.target.value)}>
            <option value="">Any risk</option>
            <option value="CRITICAL">Critical</option>
            <option value="WARNING">Warning</option>
            <option value="LOW">Low</option>
          </Select>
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
                  <th className={th}>Asset</th>
                  <th className={th}>Facility</th>
                  <th className={th}>Status</th>
                  <th className={th}>Risk</th>
                  <th className={`${th} text-right`}>P(fail ≤30)</th>
                  <th className={`${th} text-right`}>RUL (cycles)</th>
                  <th className={`${th} text-right`}>Cycle</th>
                  <th className={th}>Last maintenance</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {list.data.items.map((e) => (
                  <tr key={e.id} className="hover:bg-slate-50">
                    <td className={`${td} min-w-48`}>
                      <Link to={`/assets/${e.id}`} className="font-medium text-blue-800 hover:underline">
                        {e.asset_tag}
                      </Link>
                      <div className="text-xs text-slate-500">
                        {e.name} · {e.type_name}
                      </div>
                    </td>
                    <td className={td}>{e.facility_name}</td>
                    <td className={td}>
                      <StatusBadge status={e.status} />
                    </td>
                    <td className={`${td} whitespace-nowrap`}>
                      <RiskBadge level={e.latest_risk?.risk_level} />
                      {e.open_alerts > 0 && <span className="ml-1.5 text-xs text-red-700">{e.open_alerts} alert</span>}
                    </td>
                    <td className={`${td} text-right tabular-nums`}>{fmtPct(e.latest_risk?.probability, 1)}</td>
                    <td className={`${td} text-right tabular-nums`}>{fmtNum(e.latest_risk?.predicted_rul_cycles)}</td>
                    <td className={`${td} text-right tabular-nums`}>{e.latest_cycle ?? "—"}</td>
                    <td className={td}>{fmtDate(e.last_maintenance_at, false)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        ) : (
          <div className="p-4">
            <EmptyState title="No assets match these filters" />
          </div>
        )}
        {list.data && <Pagination total={list.data.total} limit={LIMIT} offset={query.offset} onChange={(o) => update("offset", String(o))} />}
      </Card>
      <CreateAssetModal open={creating} onClose={() => setCreating(false)} />
    </div>
  );
}
