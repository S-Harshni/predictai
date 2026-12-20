import { useMemo, useState } from "react";
import { Link } from "react-router-dom";
import { Button, Card, ErrorBox, Loading, PageHeader, Select } from "../components/ui";
import { useFacilities, useSchedule, useTechnicians } from "../hooks/queries";
import { isTechnicianOnly } from "../lib/permissions";
import { useAppSelector } from "../store";

const DAY_MS = 86_400_000;
const PRIORITY_BG: Record<string, string> = {
  CRITICAL: "border-red-500 bg-red-50",
  HIGH: "border-orange-500 bg-orange-50",
  MEDIUM: "border-blue-500 bg-blue-50",
  LOW: "border-slate-400 bg-slate-50",
};

function startOfWeek(d: Date) {
  const s = new Date(d);
  s.setHours(0, 0, 0, 0);
  s.setDate(s.getDate() - ((s.getDay() + 6) % 7)); // Monday
  return s;
}

export function CalendarPage() {
  const user = useAppSelector((s) => s.auth.user);
  const [week, setWeek] = useState(() => startOfWeek(new Date()));
  const [facility, setFacility] = useState(user?.facilities[0]?.id ?? "");
  const [technician, setTechnician] = useState("");
  const facilities = useFacilities();
  const techs = useTechnicians(isTechnicianOnly(user) ? undefined : facility || undefined);
  const end = useMemo(() => new Date(week.getTime() + 7 * DAY_MS), [week]);
  const schedule = useSchedule({ from: week.toISOString(), to: end.toISOString(), facility_id: facility || undefined, technician_id: technician || undefined });
  const days = Array.from({ length: 7 }, (_, i) => new Date(week.getTime() + i * DAY_MS));
  const today = new Date().toDateString();

  return (
    <div>
      <PageHeader
        title="Maintenance calendar"
        subtitle="Technician bookings. Overlapping bookings for one technician are rejected by the server."
        actions={
          <div className="flex items-center gap-2">
            <Button variant="secondary" size="sm" onClick={() => setWeek(new Date(week.getTime() - 7 * DAY_MS))} aria-label="Previous week">
              ←
            </Button>
            <Button variant="secondary" size="sm" onClick={() => setWeek(startOfWeek(new Date()))}>
              This week
            </Button>
            <Button variant="secondary" size="sm" onClick={() => setWeek(new Date(week.getTime() + 7 * DAY_MS))} aria-label="Next week">
              →
            </Button>
          </div>
        }
      />
      {!isTechnicianOnly(user) && (
        <div className="mb-4 grid max-w-lg grid-cols-2 gap-3">
          <Select label="Facility" value={facility} onChange={(e) => setFacility(e.target.value)}>
            <option value="">All facilities</option>
            {(facilities.data ?? []).map((f) => (
              <option key={f.id} value={f.id}>
                {f.name}
              </option>
            ))}
          </Select>
          <Select label="Technician" value={technician} onChange={(e) => setTechnician(e.target.value)}>
            <option value="">Everyone</option>
            {(techs.data ?? []).map((t) => (
              <option key={t.id} value={t.id}>
                {t.full_name}
              </option>
            ))}
          </Select>
        </div>
      )}
      <ErrorBox error={schedule.error} className="mb-3" />
      <Card padded={false}>
        <div className="flex items-center justify-between border-b border-slate-100 px-4 py-2 text-sm font-medium text-slate-700">
          {week.toLocaleDateString(undefined, { month: "long", day: "numeric" })} – {new Date(end.getTime() - DAY_MS).toLocaleDateString(undefined, { month: "long", day: "numeric", year: "numeric" })}
          {schedule.isFetching && <Loading label="Updating" />}
        </div>
        <div className="grid grid-cols-1 divide-y divide-slate-100 md:grid-cols-7 md:divide-x md:divide-y-0">
          {days.map((day) => {
            const items = (schedule.data ?? []).filter((s) => new Date(s.start_at).toDateString() === day.toDateString());
            return (
              <div key={day.toISOString()} className="min-h-40 p-2">
                <p className={`mb-2 text-xs font-semibold ${day.toDateString() === today ? "text-blue-700" : "text-slate-500"}`}>
                  {day.toLocaleDateString(undefined, { weekday: "short", day: "numeric" })}
                </p>
                <ul className="space-y-1.5">
                  {items.map((s) => (
                    <li key={s.id}>
                      <Link to={`/work-orders/${s.work_order_id}`} className={`block rounded border-l-4 px-2 py-1 text-xs hover:brightness-95 ${PRIORITY_BG[s.priority]} ${s.status === "DONE" ? "opacity-60" : ""}`}>
                        <span className="block font-medium text-slate-800">
                          {new Date(s.start_at).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" })}–{new Date(s.end_at).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" })}
                        </span>
                        <span className="block break-words text-slate-700">
                          #{s.work_order_number} {s.work_order_title}
                        </span>
                        <span className="block text-slate-500">
                          {s.asset_tag} · {s.technician_name}
                          {s.status === "DONE" ? " · done" : ""}
                        </span>
                      </Link>
                    </li>
                  ))}
                </ul>
              </div>
            );
          })}
        </div>
      </Card>
    </div>
  );
}
