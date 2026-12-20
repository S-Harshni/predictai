import { useEffect, useState } from "react";
import { api } from "../api/client";
import { Button, Card, ErrorBox, Loading, PageHeader, Select } from "../components/ui";
import { useApiMutation, usePreferences } from "../hooks/queries";
import { useAppSelector } from "../store";

export function SettingsPage() {
  const user = useAppSelector((s) => s.auth.user);
  const prefs = usePreferences();
  const [form, setForm] = useState<{ email_enabled: boolean; min_severity: "WARNING" | "CRITICAL" }>({ email_enabled: false, min_severity: "CRITICAL" });
  useEffect(() => {
    if (prefs.data) setForm(prefs.data);
  }, [prefs.data]);
  const save = useApiMutation(() => api("/notifications/preferences", { method: "PUT", body: form }), [["preferences"]]);
  return (
    <div className="max-w-2xl space-y-4">
      <PageHeader title="Settings" subtitle={`${user?.full_name} · ${user?.email}`} />
      <Card title="Notification preferences">
        {prefs.isLoading ? (
          <Loading />
        ) : (
          <form
            className="space-y-4"
            onSubmit={(e) => {
              e.preventDefault();
              save.mutate(undefined);
            }}
          >
            <ErrorBox error={save.error} />
            <p className="text-sm text-slate-600">In-app notifications are always on. E-mail is sent only when an SMTP server is configured for the deployment.</p>
            <label className="flex items-center gap-2 text-sm">
              <input type="checkbox" checked={form.email_enabled} onChange={(e) => setForm({ ...form, email_enabled: e.target.checked })} /> Also send e-mail
            </label>
            <div className="max-w-xs">
              <Select label="E-mail me for" value={form.min_severity} disabled={!form.email_enabled} onChange={(e) => setForm({ ...form, min_severity: e.target.value as "WARNING" | "CRITICAL" })}>
                <option value="CRITICAL">Critical alerts only</option>
                <option value="WARNING">Warning and critical</option>
              </Select>
            </div>
            <div className="flex items-center gap-3">
              <Button type="submit" loading={save.isPending}>
                Save
              </Button>
              {save.isSuccess && <span className="text-sm text-emerald-700">Saved</span>}
            </div>
          </form>
        )}
      </Card>
      <Card title="Access">
        <p className="text-sm text-slate-700">Roles: {user?.roles.join(", ")}</p>
        <p className="text-sm text-slate-700">Facilities: {user?.facilities.map((f) => f.name).join(", ")}</p>
      </Card>
    </div>
  );
}
