import { Link, useSearchParams } from "react-router-dom";
import type { WorkOrder, WorkOrderStatus } from "../api/types";
import { Card, EmptyState, ErrorBox, Input, Loading, PageHeader, Pagination, PriorityBadge, Select, StatusBadge, Tabs, td, th } from "../components/ui";
import { useWorkOrders } from "../hooks/queries";
import { fmtDate, fmtRelative, titleCase } from "../lib/format";
import { OPEN_STATUSES, isTechnicianOnly } from "../lib/permissions";
import { useAppSelector } from "../store";

const LIMIT = 25;
const BOARD: WorkOrderStatus[] = ["CREATED", "APPROVED", "ASSIGNED", "IN_PROGRESS", "UNDER_REVIEW"];

function Overdue({ wo }: { wo: WorkOrder }) {
  if (!wo.due_at || !OPEN_STATUSES.includes(wo.status) || new Date(wo.due_at) > new Date()) return null;
  return <span className="ml-1 text-xs font-medium text-red-700">overdue</span>;
}

function BoardView({ items }: { items: WorkOrder[] }) {
  return (
    <div className="flex gap-3 overflow-x-auto pb-2">
      {BOARD.map((status) => {
        const col = items.filter((w) => w.status === status);
        return (
          <div key={status} className="w-60 shrink-0 rounded-lg bg-slate-100/70 p-2 xl:w-auto xl:flex-1">
            <h3 className="mb-2 flex items-center justify-between px-1 text-xs font-semibold uppercase tracking-wide text-slate-600">
              {titleCase(status)} <span className="rounded-full bg-white px-1.5 text-slate-500">{col.length}</span>
            </h3>
            <ul className="space-y-2">
              {col.map((w) => (
                <li key={w.id}>
                  <Link to={`/work-orders/${w.id}`} className="block rounded-md border border-slate-200 bg-white p-2.5 shadow-sm hover:border-blue-300">
                    <div className="flex items-start justify-between gap-2">
                      <span className="text-xs text-slate-500">#{w.number}</span>
                      <PriorityBadge priority={w.priority} />
                    </div>
                    <p className="mt-1 text-sm font-medium text-slate-800">{w.title}</p>
                    <p className="mt-1 text-xs text-slate-500">
                      {w.asset_tag} · {w.assignee_name ?? "unassigned"}
                    </p>
                    {w.due_at && (
                      <p className="text-xs text-slate-500">
                        due {fmtRelative(w.due_at)}
                        <Overdue wo={w} />
                      </p>
                    )}
                  </Link>
                </li>
              ))}
              {col.length === 0 && <li className="px-1 text-xs text-slate-400">Empty</li>}
            </ul>
          </div>
        );
      })}
    </div>
  );
}

export function WorkOrdersPage() {
  const user = useAppSelector((s) => s.auth.user);
  const [params, setParams] = useSearchParams();
  const view = (params.get("view") as "list" | "board") ?? "list";
  const scope = params.get("scope") ?? "open";
  const query = {
    status: scope === "open" ? OPEN_STATUSES : scope === "closed" ? ["COMPLETED", "CANCELLED"] : undefined,
    priority: params.get("priority") ?? undefined,
    q: params.get("q") ?? undefined,
    limit: view === "board" ? 100 : LIMIT,
    offset: view === "board" ? 0 : Number(params.get("offset") ?? 0),
  };
  const list = useWorkOrders(query);
  const set = (k: string, v: string) => {
    const next = new URLSearchParams(params);
    if (v) next.set(k, v);
    else next.delete(k);
    if (k !== "offset") next.delete("offset");
    setParams(next, { replace: true });
  };

  return (
    <div>
      <PageHeader title={isTechnicianOnly(user) ? "My work orders" : "Work orders"} subtitle="Approve, assign, execute and review maintenance work." />
      <div className="mb-3 flex flex-wrap items-end justify-between gap-3">
        <Tabs
          value={view}
          onChange={(v) => set("view", v)}
          items={[
            { value: "list", label: "List" },
            { value: "board", label: "Board" },
          ]}
        />
        <div className="grid grid-cols-3 gap-2">
          <Input label="Search" placeholder="Title or number" defaultValue={query.q} onChange={(e) => set("q", e.target.value)} />
          <Select label="Show" value={scope} onChange={(e) => set("scope", e.target.value === "open" ? "" : e.target.value)}>
            <option value="open">Open</option>
            <option value="closed">Closed</option>
            <option value="all">All</option>
          </Select>
          <Select label="Priority" value={query.priority ?? ""} onChange={(e) => set("priority", e.target.value)}>
            <option value="">Any</option>
            {["CRITICAL", "HIGH", "MEDIUM", "LOW"].map((p) => (
              <option key={p} value={p}>
                {titleCase(p)}
              </option>
            ))}
          </Select>
        </div>
      </div>
      {list.isLoading ? (
        <Loading />
      ) : list.error ? (
        <ErrorBox error={list.error} />
      ) : view === "board" ? (
        <BoardView items={list.data?.items ?? []} />
      ) : (
        <Card padded={false}>
          {list.data?.items.length ? (
            <div className="overflow-x-auto">
              <table className="w-full">
                <thead className="bg-slate-50">
                  <tr>
                    <th className={th}>Order</th>
                    <th className={th}>Asset</th>
                    <th className={th}>Priority</th>
                    <th className={th}>Status</th>
                    <th className={th}>Assignee</th>
                    <th className={th}>Due</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100">
                  {list.data.items.map((w) => (
                    <tr key={w.id} className="hover:bg-slate-50">
                      <td className={td}>
                        <Link to={`/work-orders/${w.id}`} className="font-medium text-blue-800 hover:underline">
                          #{w.number} {w.title}
                        </Link>
                      </td>
                      <td className={td}>{w.asset_tag}</td>
                      <td className={td}>
                        <PriorityBadge priority={w.priority} />
                      </td>
                      <td className={td}>
                        <StatusBadge status={w.status} />
                      </td>
                      <td className={td}>{w.assignee_name ?? "—"}</td>
                      <td className={td}>
                        {fmtDate(w.due_at)}
                        <Overdue wo={w} />
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          ) : (
            <div className="p-4">
              <EmptyState title="No work orders" />
            </div>
          )}
          {list.data && <Pagination total={list.data.total} limit={LIMIT} offset={query.offset} onChange={(o) => set("offset", String(o))} />}
        </Card>
      )}
    </div>
  );
}
