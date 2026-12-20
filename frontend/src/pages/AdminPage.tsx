import { useState, type FormEvent } from "react";
import { api } from "../api/client";
import type { Role, User } from "../api/types";
import { Badge, Button, Card, EmptyState, ErrorBox, Input, Loading, Modal, PageHeader, Pagination, Select, Tabs, td, th } from "../components/ui";
import { useApiMutation, useAudit, useFacilities, useFailedJobs, useUsers } from "../hooks/queries";
import { fmtDate, titleCase } from "../lib/format";
import { can } from "../lib/permissions";
import { useAppSelector } from "../store";

function CreateUserModal({ open, onClose }: { open: boolean; onClose: () => void }) {
  const user = useAppSelector((s) => s.auth.user);
  const facilities = useFacilities();
  const adminMode = can(user, "users.manage");
  const [f, setF] = useState({ email: "", full_name: "", password: "", role: "TECHNICIAN" as Role, facility_ids: [] as string[] });
  const create = useApiMutation(() => api<User>("/admin/users", { method: "POST", body: f }), [["users"], ["technicians"]]);
  const submit = (e: FormEvent) => {
    e.preventDefault();
    create.mutate(undefined, { onSuccess: onClose });
  };
  return (
    <Modal
      open={open}
      onClose={onClose}
      title={adminMode ? "Create user" : "Create technician account"}
      footer={
        <>
          <Button variant="secondary" onClick={onClose}>
            Cancel
          </Button>
          <Button type="submit" form="create-user" loading={create.isPending}>
            Create
          </Button>
        </>
      }
    >
      <form id="create-user" onSubmit={submit} className="space-y-3">
        <ErrorBox error={create.error} />
        <Input label="Full name" required value={f.full_name} onChange={(e) => setF({ ...f, full_name: e.target.value })} />
        <Input label="Email" type="email" required value={f.email} onChange={(e) => setF({ ...f, email: e.target.value })} />
        <Input label="Initial password" type="password" required minLength={12} autoComplete="new-password" hint="At least 12 characters. Share it securely; the user should change it." value={f.password} onChange={(e) => setF({ ...f, password: e.target.value })} />
        <Select label="Role" value={f.role} disabled={!adminMode} onChange={(e) => setF({ ...f, role: e.target.value as Role })}>
          <option value="TECHNICIAN">Technician</option>
          {adminMode && <option value="MANAGER">Manager</option>}
          {adminMode && <option value="ADMIN">Admin</option>}
        </Select>
        <fieldset>
          <legend className="mb-1 text-sm font-medium text-slate-700">Facility access</legend>
          {(facilities.data ?? []).map((fac) => (
            <label key={fac.id} className="flex items-center gap-2 text-sm">
              <input
                type="checkbox"
                checked={f.facility_ids.includes(fac.id)}
                onChange={(e) => setF({ ...f, facility_ids: e.target.checked ? [...f.facility_ids, fac.id] : f.facility_ids.filter((x) => x !== fac.id) })}
              />
              {fac.name}
            </label>
          ))}
        </fieldset>
      </form>
    </Modal>
  );
}

function UsersTab() {
  const user = useAppSelector((s) => s.auth.user);
  const facilities = useFacilities();
  const [q, setQ] = useState("");
  const [offset, setOffset] = useState(0);
  const [creating, setCreating] = useState(false);
  const users = useUsers({ q: q || undefined, limit: 25, offset });
  const update = useApiMutation((v: { id: string; body: Record<string, unknown> }) => api<User>(`/admin/users/${v.id}`, { method: "PATCH", body: v.body }), [["users"]]);
  const name = (id: string) => facilities.data?.find((f) => f.id === id)?.name ?? "other facility";
  return (
    <Card
      padded={false}
      title="Users"
      actions={
        (can(user, "users.manage") || can(user, "users.create_technician")) && (
          <Button size="sm" onClick={() => setCreating(true)}>
            {can(user, "users.manage") ? "Create user" : "Create technician"}
          </Button>
        )
      }
    >
      <div className="p-4">
        <Input label="Search" placeholder="Name or email" value={q} onChange={(e) => (setQ(e.target.value), setOffset(0))} />
      </div>
      <ErrorBox error={update.error} className="mx-4 mb-3" />
      {users.isLoading ? (
        <Loading />
      ) : (
        <table className="w-full">
          <thead className="bg-slate-50">
            <tr>
              <th className={th}>User</th>
              <th className={th}>Roles</th>
              <th className={th}>Facilities</th>
              <th className={th}>Status</th>
              <th className={th} />
            </tr>
          </thead>
          <tbody className="divide-y divide-slate-100">
            {users.data?.items.map((u) => (
              <tr key={u.id}>
                <td className={td}>
                  <span className="font-medium">{u.full_name}</span>
                  <div className="text-xs text-slate-500">{u.email}</div>
                </td>
                <td className={td}>{u.roles.map(titleCase).join(", ")}</td>
                <td className={td}>{u.facility_ids.map(name).join(", ")}</td>
                <td className={td}>{u.active ? <Badge className="bg-emerald-50 text-emerald-700 ring-emerald-600/20">Active</Badge> : <Badge className="bg-slate-100 text-slate-500 ring-slate-300">Disabled</Badge>}</td>
                <td className={`${td} text-right`}>
                  {can(user, "users.manage") && u.id !== user?.id && (
                    <Button size="sm" variant="ghost" onClick={() => update.mutate({ id: u.id, body: { active: !u.active } })}>
                      {u.active ? "Disable" : "Enable"}
                    </Button>
                  )}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
      {users.data && <Pagination total={users.data.total} limit={25} offset={offset} onChange={setOffset} />}
      {creating && <CreateUserModal open={creating} onClose={() => setCreating(false)} />}
    </Card>
  );
}

function AuditTab() {
  const [entity, setEntity] = useState("");
  const [offset, setOffset] = useState(0);
  const audit = useAudit({ entity_type: entity || undefined, limit: 50, offset });
  return (
    <Card padded={false} title="Audit log">
      <div className="max-w-xs p-4">
        <Select label="Entity" value={entity} onChange={(e) => (setEntity(e.target.value), setOffset(0))}>
          <option value="">All</option>
          {["work_order", "equipment", "alert", "spare_part", "user", "session", "report", "failed_job"].map((x) => (
            <option key={x} value={x}>
              {titleCase(x)}
            </option>
          ))}
        </Select>
      </div>
      {audit.isLoading ? (
        <Loading />
      ) : audit.data?.items.length ? (
        <div className="overflow-x-auto">
          <table className="w-full">
            <thead className="bg-slate-50">
              <tr>
                <th className={th}>When</th>
                <th className={th}>Who</th>
                <th className={th}>Action</th>
                <th className={th}>Details</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100">
              {audit.data.items.map((a) => (
                <tr key={a.id}>
                  <td className={`${td} whitespace-nowrap`}>{fmtDate(a.created_at)}</td>
                  <td className={td}>{a.actor_name ?? "system"}</td>
                  <td className={td}>
                    <code className="text-xs">{a.action}</code>
                  </td>
                  <td className={`${td} max-w-md truncate font-mono text-[11px] text-slate-500`} title={JSON.stringify(a.metadata)}>
                    {JSON.stringify(a.metadata)}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      ) : (
        <div className="p-4">
          <EmptyState title="No audit entries" />
        </div>
      )}
      {audit.data && <Pagination total={audit.data.total} limit={50} offset={offset} onChange={setOffset} />}
    </Card>
  );
}

function JobsTab() {
  const jobs = useFailedJobs(true);
  const replay = useApiMutation((id: string) => api(`/admin/jobs/failed/${id}/replay`, { method: "POST" }), [["failed-jobs"]]);
  return (
    <Card padded={false} title="Failed background jobs">
      <ErrorBox error={replay.error} className="m-4" />
      {jobs.isLoading ? (
        <Loading />
      ) : jobs.data?.length ? (
        <table className="w-full">
          <thead className="bg-slate-50">
            <tr>
              <th className={th}>Job</th>
              <th className={th}>Error</th>
              <th className={th}>Attempts</th>
              <th className={th}>When</th>
              <th className={th} />
            </tr>
          </thead>
          <tbody className="divide-y divide-slate-100">
            {jobs.data.map((j) => (
              <tr key={j.id}>
                <td className={td}>
                  <code className="text-xs">{j.task_name}</code>
                </td>
                <td className={`${td} max-w-sm truncate text-xs`} title={j.error}>
                  {j.error}
                </td>
                <td className={td}>{j.attempts}</td>
                <td className={td}>{fmtDate(j.created_at)}</td>
                <td className={`${td} text-right`}>
                  {j.replayable && (
                    <Button size="sm" variant="secondary" loading={replay.isPending && replay.variables === j.id} onClick={() => replay.mutate(j.id)}>
                      Replay
                    </Button>
                  )}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      ) : (
        <div className="p-4">
          <EmptyState title="No failed jobs" />
        </div>
      )}
    </Card>
  );
}

export function AdminPage() {
  const user = useAppSelector((s) => s.auth.user);
  const showUsers = can(user, "users.manage") || can(user, "users.create_technician");
  const showJobs = can(user, "jobs.replay");
  const [tab, setTab] = useState<"users" | "audit" | "jobs">(showUsers ? "users" : "audit");
  const items = [...(showUsers ? [{ value: "users" as const, label: "Users & access" }] : []), { value: "audit" as const, label: "Audit log" }, ...(showJobs ? [{ value: "jobs" as const, label: "Failed jobs" }] : [])];
  return (
    <div className="space-y-4">
      <PageHeader title="Admin & audit" subtitle={can(user, "users.manage") ? "Organization users, facility access, audit trail and job recovery." : "Your scope of the audit trail."} />
      <Tabs value={tab} onChange={setTab} items={items} />
      {tab === "users" && showUsers && <UsersTab />}
      {tab === "audit" && <AuditTab />}
      {tab === "jobs" && showJobs && <JobsTab />}
    </div>
  );
}
