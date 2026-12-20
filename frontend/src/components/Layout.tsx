import { useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { Link, NavLink, Outlet, useNavigate } from "react-router-dom";
import { api, logout } from "../api/client";
import { useNotifications } from "../hooks/queries";
import { useLiveUpdates } from "../hooks/useLive";
import { fmtRelative } from "../lib/format";
import { can } from "../lib/permissions";
import { useAppSelector } from "../store";

const NAV = [
  { to: "/", label: "Dashboard", perm: "analytics.read" },
  { to: "/assets", label: "Assets", perm: "assets.read" },
  { to: "/monitoring", label: "Live monitoring", perm: "assets.read" },
  { to: "/work-orders", label: "Work orders", perm: "work_orders.read" },
  { to: "/calendar", label: "Calendar", perm: "schedule.read" },
  { to: "/parts", label: "Parts", perm: "parts.read" },
  { to: "/analytics", label: "Analytics", perm: "analytics.read" },
  { to: "/models", label: "Models", perm: "models.read" },
  { to: "/admin", label: "Admin & audit", perm: "audit.read" },
];

export function ConnectionIndicator() {
  const { connection, attempts } = useAppSelector((s) => s.live);
  const map = {
    open: ["bg-emerald-500", "Live"],
    connecting: ["bg-amber-400", "Connecting"],
    reconnecting: ["bg-amber-500", `Reconnecting${attempts ? ` (attempt ${attempts})` : ""}`],
    offline: ["bg-red-500", "Offline: polling"],
    idle: ["bg-slate-300", "Not connected"],
  } as const;
  const [dot, label] = map[connection];
  return (
    <span className="inline-flex items-center gap-1.5 text-xs text-slate-600" aria-live="polite" data-testid="connection-state">
      <span className={`size-2 rounded-full ${dot}`} /> {label}
    </span>
  );
}

function NotificationsMenu() {
  const [open, setOpen] = useState(false);
  const { data } = useNotifications();
  const qc = useQueryClient();
  const navigate = useNavigate();
  const items = data?.items ?? [];
  const markRead = async (id: string) => {
    await api(`/notifications/${id}/read`, { method: "POST" });
    void qc.invalidateQueries({ queryKey: ["notifications"] });
  };
  return (
    <div className="relative">
      <button onClick={() => setOpen((o) => !o)} className="relative rounded-md p-2 text-slate-600 hover:bg-slate-100" aria-label={`Notifications (${data?.total ?? 0} unread)`} aria-expanded={open}>
        <svg viewBox="0 0 24 24" className="size-5" fill="none" stroke="currentColor" strokeWidth="1.8" aria-hidden>
          <path d="M6 8a6 6 0 1 1 12 0c0 7 3 8 3 8H3s3-1 3-8M10.3 21a1.94 1.94 0 0 0 3.4 0" strokeLinecap="round" strokeLinejoin="round" />
        </svg>
        {(data?.total ?? 0) > 0 && <span className="absolute right-1 top-1 min-w-4 rounded-full bg-red-600 px-1 text-[10px] font-semibold leading-4 text-white">{data?.total}</span>}
      </button>
      {open && (
        <div className="absolute right-0 z-30 mt-2 w-80 rounded-lg border border-slate-200 bg-white shadow-lg">
          <div className="flex items-center justify-between border-b border-slate-100 px-3 py-2">
            <span className="text-sm font-semibold">Notifications</span>
            {items.length > 0 && (
              <button
                className="text-xs text-blue-700 hover:underline"
                onClick={async () => {
                  await api("/notifications/read-all", { method: "POST" });
                  void qc.invalidateQueries({ queryKey: ["notifications"] });
                }}
              >
                Mark all read
              </button>
            )}
          </div>
          <ul className="max-h-96 divide-y divide-slate-100 overflow-auto">
            {items.length === 0 && <li className="px-3 py-6 text-center text-sm text-slate-500">You're all caught up.</li>}
            {items.map((n) => (
              <li key={n.id}>
                <button
                  className="block w-full px-3 py-2 text-left hover:bg-slate-50"
                  onClick={() => {
                    void markRead(n.id);
                    setOpen(false);
                    if (n.work_order_id) navigate(`/work-orders/${n.work_order_id}`);
                    else if (n.alert_id) navigate("/monitoring");
                  }}
                >
                  <p className="text-sm font-medium text-slate-800">{n.title}</p>
                  <p className="line-clamp-2 text-xs text-slate-500">{n.body}</p>
                  <p className="mt-0.5 text-[11px] text-slate-400">{fmtRelative(n.created_at)}</p>
                </button>
              </li>
            ))}
          </ul>
        </div>
      )}
    </div>
  );
}

export function Layout() {
  useLiveUpdates();
  const user = useAppSelector((s) => s.auth.user);
  const navigate = useNavigate();
  const qc = useQueryClient();
  const [menu, setMenu] = useState(false);

  return (
    <div className="flex min-h-screen">
      <a href="#main" className="sr-only focus:not-sr-only focus:absolute focus:left-2 focus:top-2 focus:z-50 focus:rounded focus:bg-white focus:px-3 focus:py-2">
        Skip to content
      </a>
      <aside className={`${menu ? "flex" : "hidden"} fixed inset-y-0 z-40 w-60 flex-col border-r border-slate-200 bg-white md:static md:flex`}>
        <Link to="/" className="flex items-center gap-2 px-5 py-4">
          <img src="/favicon.svg" alt="" className="size-7" />
          <span className="text-lg font-semibold tracking-tight">PredictAI</span>
        </Link>
        <nav className="flex-1 space-y-0.5 px-3" aria-label="Main">
          {NAV.filter((n) => can(user, n.perm)).map((n) => (
            <NavLink
              key={n.to}
              to={n.to}
              end={n.to === "/"}
              onClick={() => setMenu(false)}
              className={({ isActive }) => `block rounded-md px-3 py-2 text-sm font-medium ${isActive ? "bg-blue-50 text-blue-800" : "text-slate-600 hover:bg-slate-50 hover:text-slate-900"}`}
            >
              {n.label}
            </NavLink>
          ))}
        </nav>
        <div className="border-t border-slate-100 px-5 py-3 text-[11px] leading-snug text-slate-400">Demo data: NASA C-MAPSS FD001 (simulated) replayed as live telemetry.</div>
      </aside>
      <div className="flex min-w-0 flex-1 flex-col">
        <header className="sticky top-0 z-20 flex items-center justify-between gap-3 border-b border-slate-200 bg-white/95 px-4 py-2.5 backdrop-blur md:px-6">
          <button className="rounded-md p-2 text-slate-600 hover:bg-slate-100 md:hidden" onClick={() => setMenu((m) => !m)} aria-label="Toggle navigation">
            ☰
          </button>
          <ConnectionIndicator />
          <div className="flex items-center gap-2">
            <NotificationsMenu />
            <Link to="/settings" className="hidden text-right sm:block" title="Settings">
              <p className="text-sm font-medium leading-tight text-slate-800">{user?.full_name}</p>
              <p className="text-[11px] leading-tight text-slate-500">{user?.roles.map((r) => r.charAt(0) + r.slice(1).toLowerCase()).join(", ")}</p>
            </Link>
            <button
              className="rounded-md px-2.5 py-1.5 text-sm text-slate-600 hover:bg-slate-100"
              onClick={async () => {
                await logout();
                qc.clear();
                navigate("/login");
              }}
            >
              Sign out
            </button>
          </div>
        </header>
        <main id="main" className="mx-auto w-full max-w-7xl flex-1 px-4 py-6 md:px-6">
          <Outlet />
        </main>
      </div>
    </div>
  );
}
