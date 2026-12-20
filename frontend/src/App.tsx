import { useQueryClient } from "@tanstack/react-query";
import { useEffect, type ReactNode } from "react";
import { Navigate, Route, Routes, useLocation } from "react-router-dom";
import { refreshSession, setSessionListener } from "./api/client";
import { Layout } from "./components/Layout";
import { Loading } from "./components/ui";
import { can } from "./lib/permissions";
import { AdminPage } from "./pages/AdminPage";
import { AnalyticsPage } from "./pages/AnalyticsPage";
import { AssetDetailPage } from "./pages/AssetDetailPage";
import { AssetsPage } from "./pages/AssetsPage";
import { CalendarPage } from "./pages/CalendarPage";
import { DashboardPage } from "./pages/DashboardPage";
import { LoginPage } from "./pages/LoginPage";
import { ModelsPage } from "./pages/ModelsPage";
import { MonitoringPage } from "./pages/MonitoringPage";
import { NotFoundPage } from "./pages/NotFoundPage";
import { PartsPage } from "./pages/PartsPage";
import { SettingsPage } from "./pages/SettingsPage";
import { WorkOrderDetailPage } from "./pages/WorkOrderDetailPage";
import { WorkOrdersPage } from "./pages/WorkOrdersPage";
import { signedIn, signedOut, store, useAppSelector } from "./store";

function Protected({ children, permission }: { children: ReactNode; permission?: string }) {
  const { status, user } = useAppSelector((s) => s.auth);
  const location = useLocation();
  if (status === "checking") return <Loading label="Restoring session" />;
  if (status === "signed_out") return <Navigate to="/login" replace state={{ from: location.pathname }} />;
  if (permission && !can(user, permission)) return <Navigate to="/work-orders" replace />;
  return <>{children}</>;
}

export function App() {
  const qc = useQueryClient();
  useEffect(() => {
    setSessionListener((session) => {
      if (session) store.dispatch(signedIn(session.user));
      else {
        store.dispatch(signedOut({ expired: true }));
        qc.clear();
      }
    });
    // Restore a session from the refresh cookie (the access token itself is only ever kept in memory).
    void refreshSession().then((s) => {
      if (!s) store.dispatch(signedOut());
    });
  }, [qc]);

  return (
    <Routes>
      <Route path="/login" element={<LoginPage />} />
      <Route
        element={
          <Protected>
            <Layout />
          </Protected>
        }
      >
        <Route index element={<Protected permission="analytics.read"><DashboardPage /></Protected>} />
        <Route path="assets" element={<AssetsPage />} />
        <Route path="assets/:id" element={<AssetDetailPage />} />
        <Route path="monitoring" element={<MonitoringPage />} />
        <Route path="work-orders" element={<WorkOrdersPage />} />
        <Route path="work-orders/:id" element={<WorkOrderDetailPage />} />
        <Route path="calendar" element={<CalendarPage />} />
        <Route path="parts" element={<PartsPage />} />
        <Route path="analytics" element={<AnalyticsPage />} />
        <Route path="models" element={<ModelsPage />} />
        <Route path="admin" element={<AdminPage />} />
        <Route path="settings" element={<SettingsPage />} />
        <Route path="*" element={<NotFoundPage />} />
      </Route>
    </Routes>
  );
}
