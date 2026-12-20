import { keepPreviousData, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "../api/client";
import type {
  Alert,
  AuditEntry,
  Downtime,
  Equipment,
  EquipmentHistory,
  EquipmentType,
  FailedJob,
  Facility,
  ModelPerformance,
  Notification,
  Overview,
  Page,
  Part,
  PredictionRow,
  PredictResult,
  Reading,
  Report,
  ScheduleEntry,
  User,
  WorkOrder,
} from "../api/types";

type Query = Record<string, string | number | boolean | string[] | undefined | null>;

/** Query keys are grouped by resource so a live event can invalidate exactly what it affects. */
export const keys = {
  equipment: ["equipment"] as const,
  workOrders: ["work-orders"] as const,
  alerts: ["alerts"] as const,
  analytics: ["analytics"] as const,
  notifications: ["notifications"] as const,
  parts: ["parts"] as const,
  schedule: ["schedule"] as const,
  predictions: ["predictions"] as const,
  sensors: ["sensors"] as const,
};

export const useFacilities = () => useQuery({ queryKey: ["facilities"], queryFn: () => api<Facility[]>("/facilities"), staleTime: 300_000 });
export const useEquipmentTypes = () => useQuery({ queryKey: ["equipment-types"], queryFn: () => api<EquipmentType[]>("/equipment-types"), staleTime: 300_000 });

export const useEquipmentList = (query: Query) =>
  useQuery({ queryKey: [...keys.equipment, "list", query], queryFn: () => api<Page<Equipment>>("/equipment", { query }), placeholderData: keepPreviousData });

export const useEquipment = (id: string | undefined) =>
  useQuery({ queryKey: [...keys.equipment, "detail", id], queryFn: () => api<Equipment>(`/equipment/${id}`), enabled: Boolean(id) });

export const useEquipmentHistory = (id: string | undefined) =>
  useQuery({ queryKey: [...keys.equipment, "history", id], queryFn: () => api<EquipmentHistory>(`/equipment/${id}/history`), enabled: Boolean(id) });

export const useSensors = (id: string | undefined, fromCycle?: number) =>
  useQuery({
    queryKey: [...keys.sensors, id, fromCycle],
    queryFn: () => api<{ items: Reading[]; next_cursor: number | null }>(`/equipment/${id}/sensors`, { query: { from_cycle: fromCycle, limit: 1000 } }),
    enabled: Boolean(id),
  });

export const usePredictions = (id: string | undefined) =>
  useQuery({ queryKey: [...keys.predictions, id], queryFn: () => api<{ items: PredictionRow[]; next_cursor: number | null }>(`/equipment/${id}/predictions`, { query: { limit: 300 } }), enabled: Boolean(id) });

export const useAlerts = (query: Query) =>
  useQuery({ queryKey: [...keys.alerts, query], queryFn: () => api<Page<Alert>>("/alerts", { query }), placeholderData: keepPreviousData });

export const useWorkOrders = (query: Query) =>
  useQuery({ queryKey: [...keys.workOrders, "list", query], queryFn: () => api<Page<WorkOrder>>("/work-orders", { query }), placeholderData: keepPreviousData });

export const useWorkOrder = (id: string | undefined) =>
  useQuery({ queryKey: [...keys.workOrders, "detail", id], queryFn: () => api<WorkOrder>(`/work-orders/${id}`), enabled: Boolean(id) });

export const useSchedule = (query: Query) =>
  useQuery({ queryKey: [...keys.schedule, query], queryFn: () => api<ScheduleEntry[]>("/maintenance/schedule", { query }), placeholderData: keepPreviousData });

export const useParts = (query: Query) =>
  useQuery({ queryKey: [...keys.parts, query], queryFn: () => api<Page<Part>>("/parts", { query }), placeholderData: keepPreviousData });

export const useTechnicians = (facilityId: string | undefined) =>
  useQuery({
    queryKey: ["technicians", facilityId],
    queryFn: () => api<Array<{ id: string; full_name: string; email: string }>>("/technicians", { query: { facility_id: facilityId } }),
    enabled: Boolean(facilityId),
  });

export const useOverview = (query: Query) =>
  useQuery({ queryKey: [...keys.analytics, "overview", query], queryFn: () => api<Overview>("/analytics/overview", { query }), placeholderData: keepPreviousData });

export const useDowntime = (query: Query) =>
  useQuery({ queryKey: [...keys.analytics, "downtime", query], queryFn: () => api<Downtime>("/analytics/downtime", { query }), placeholderData: keepPreviousData });

export const useModels = () => useQuery({ queryKey: ["models"], queryFn: () => api<ModelPerformance>("/models/performance"), staleTime: 60_000 });

export const useReports = () =>
  useQuery({
    queryKey: ["reports"],
    queryFn: () => api<Report[]>("/reports"),
    refetchInterval: (q) => (q.state.data?.some((r) => r.status === "QUEUED" || r.status === "RUNNING") ? 1500 : false),
  });

export const useNotifications = () =>
  useQuery({ queryKey: [...keys.notifications], queryFn: () => api<Page<Notification>>("/notifications", { query: { unread: true, limit: 20 } }), refetchInterval: 60_000 });

export const useUsers = (query: Query, enabled = true) =>
  useQuery({ queryKey: ["users", query], queryFn: () => api<Page<User>>("/admin/users", { query }), enabled, placeholderData: keepPreviousData });

export const useAudit = (query: Query) =>
  useQuery({ queryKey: ["audit", query], queryFn: () => api<Page<AuditEntry>>("/audit-logs", { query }), placeholderData: keepPreviousData });

export const useFailedJobs = (enabled: boolean) => useQuery({ queryKey: ["failed-jobs"], queryFn: () => api<FailedJob[]>("/admin/jobs/failed"), enabled });

export const usePreferences = () => useQuery({ queryKey: ["preferences"], queryFn: () => api<{ email_enabled: boolean; min_severity: "WARNING" | "CRITICAL" }>("/notifications/preferences") });

/** Mutation helper that invalidates the given resource groups on success. */
export function useApiMutation<TBody, TResult>(fn: (body: TBody) => Promise<TResult>, invalidate: ReadonlyArray<readonly string[]>) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: fn,
    onSuccess: () => {
      invalidate.forEach((key) => qc.invalidateQueries({ queryKey: key }));
    },
  });
}

export const runPrediction = (assetTag: string) => api<PredictResult>("/predict/failure", { method: "POST", body: { equipment_id: assetTag } });
