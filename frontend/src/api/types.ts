export type Role = "ADMIN" | "MANAGER" | "TECHNICIAN";
export type RiskLevel = "LOW" | "WARNING" | "CRITICAL";
export type WorkOrderStatus = "CREATED" | "APPROVED" | "ASSIGNED" | "IN_PROGRESS" | "UNDER_REVIEW" | "COMPLETED" | "CANCELLED";
export type Priority = "LOW" | "MEDIUM" | "HIGH" | "CRITICAL";

export interface Page<T> {
  items: T[];
  total: number;
  limit: number;
  offset: number;
}

export interface Facility {
  id: string;
  name: string;
  timezone: string;
}

export interface Me {
  id: string;
  email: string;
  full_name: string;
  org_id: string;
  roles: Role[];
  permissions: string[];
  facilities: Facility[];
}

export interface Session {
  access_token: string;
  expires_in: number;
  csrf_token: string;
  user: Me;
}

export interface LatestRisk {
  cycle: number;
  probability: number;
  risk_level: RiskLevel;
  predicted_rul_cycles: number | null;
  created_at: string;
}

export interface Equipment {
  id: string;
  asset_tag: string;
  serial_number: string;
  name: string;
  status: "ACTIVE" | "UNDER_MAINTENANCE" | "OUT_OF_SERVICE" | "ARCHIVED";
  facility_id: string;
  facility_name: string;
  type_id: string;
  type_name: string;
  sensor_schema: string | null;
  installed_at: string | null;
  last_maintenance_at: string | null;
  provenance: Record<string, unknown>;
  version: number;
  latest_risk: LatestRisk | null;
  latest_cycle: number | null;
  open_alerts: number;
  created_at: string;
  updated_at: string;
}

export interface EquipmentType {
  id: string;
  name: string;
  sensor_schema: string | null;
  description: string;
}

export interface Reading {
  cycle: number;
  observed_at: string;
  source_id: string;
  values: Record<string, number>;
}

export interface Contribution {
  feature: string;
  value?: number;
  contribution: number;
}

export interface PredictionRow {
  id: string;
  cycle: number;
  probability: number;
  horizon_cycles: number;
  risk_level: RiskLevel;
  predicted_rul_cycles: number | null;
  failure_model_version: string;
  rul_model_version: string | null;
  explanation: Contribution[] | null;
  created_at: string;
}

export interface PredictResult {
  equipment_id: string;
  equipment_uuid: string;
  operating_cycle: number;
  failure_probability: number;
  prediction_horizon_cycles: number;
  remaining_useful_life_cycles: number;
  risk_level: RiskLevel;
  recommended_action: string;
  failure_model_version: string;
  rul_model_version: string;
  explanation: Contribution[] | null;
  alert_id: string | null;
  model_latency_ms: number;
}

export interface EquipmentHistory {
  maintenance: Array<{ id: string; work_order_id: string | null; actual_start: string; actual_end: string; labor_hours: number; labor_cost: number; parts_cost: number; maintenance_type: string; notes: string; provenance: string }>;
  failures: Array<{ id: string; occurred_at: string; failure_type: string; downtime_hours: number; provenance: string; notes: string }>;
  work_orders: Array<{ id: string; number: number; title: string; status: WorkOrderStatus; priority: Priority; assignee: string | null; created_at: string; completed_at: string | null }>;
}

export interface Alert {
  id: string;
  facility_id: string;
  equipment_id: string;
  asset_tag: string;
  equipment_name: string;
  prediction_id: string | null;
  severity: "WARNING" | "CRITICAL";
  status: "OPEN" | "ACKNOWLEDGED" | "RESOLVED";
  message: string;
  recommended_action: string;
  occurrences: number;
  acknowledged_at: string | null;
  resolved_at: string | null;
  created_at: string;
  updated_at: string;
}

export interface ScheduleEntry {
  id: string;
  work_order_id: string;
  work_order_number: number;
  work_order_title: string;
  equipment_id: string;
  asset_tag: string;
  technician_id: string;
  technician_name: string;
  start_at: string;
  end_at: string;
  status: "SCHEDULED" | "DONE" | "CANCELLED";
  priority: Priority;
}

export interface PartUse {
  part_id: string;
  sku: string;
  name: string;
  reserved: number;
  consumed: number;
  released: number;
  unit_cost: number;
}

export interface WorkOrder {
  id: string;
  number: number;
  facility_id: string;
  equipment_id: string;
  asset_tag: string;
  equipment_name: string;
  alert_id: string | null;
  title: string;
  description: string;
  reason: string;
  priority: Priority;
  status: WorkOrderStatus;
  due_at: string | null;
  assignee_id: string | null;
  assignee_name: string | null;
  started_at: string | null;
  submitted_at: string | null;
  completed_at: string | null;
  repair_notes: string | null;
  review_notes: string | null;
  cancel_reason: string | null;
  version: number;
  created_at: string;
  updated_at: string;
  allowed_transitions: string[];
  history?: Array<{ old_status: string | null; new_status: string; actor: string | null; reason: string | null; created_at: string }>;
  schedule?: ScheduleEntry[];
  parts?: PartUse[];
}

export interface Part {
  id: string;
  facility_id: string;
  sku: string;
  name: string;
  unit_cost: number;
  quantity_on_hand: number;
  quantity_reserved: number;
  quantity_available: number;
  reorder_level: number;
  below_reorder: boolean;
  updated_at: string;
}

export interface Notification {
  id: string;
  title: string;
  body: string;
  alert_id: string | null;
  work_order_id: string | null;
  read_at: string | null;
  created_at: string;
}

export interface Kpis {
  asset_count: number;
  asset_hours: number;
  failures: number;
  maintenance_jobs: number;
  downtime_hours: number;
  unplanned_downtime_hours: number;
  mtbf_hours: number | null;
  mttr_hours: number | null;
  availability: number | null;
  maintenance_cost: number;
  labor_cost: number;
  parts_cost: number;
  jobs_by_type: Record<string, number>;
}

export interface Overview {
  generated_at: string;
  period: { from: string; to: string };
  assets: { total: number; by_status: Record<string, number>; by_risk: Record<RiskLevel, number>; without_prediction: number };
  alerts: { active: number; by_severity: Record<string, number> };
  work_orders: { open: number; by_status: Record<string, number>; overdue: number };
  parts_below_reorder: number;
  kpis: Kpis;
  top_risk: Array<{ equipment_id: string; asset_tag: string; name: string; cycle: number; probability: number; risk_level: RiskLevel; predicted_rul_cycles: number | null; created_at: string }>;
  upcoming_maintenance: Array<{ start_at: string; end_at: string; work_order_id: string; number: number; title: string; priority: Priority; asset_tag: string; technician: string }>;
}

export interface Downtime {
  period: { from: string; to: string; bucket: string };
  series: Array<{ bucket: string; unplanned_hours: number; planned_hours: number; failures: number; cost: number }>;
  by_asset: Array<{ equipment_id: string; asset_tag: string; name: string; type_name: string; failures: number; unplanned_hours: number; planned_hours: number; cost: number; downtime_rank: number }>;
  by_failure_type: Array<{ failure_type: string; failures: number; hours: number; mean_hours: number }>;
  kpis: Kpis;
}

export interface ModelInfo {
  id: string;
  version: string;
  task: "failure_30" | "rul" | "ai4i_failure";
  dataset: string;
  algorithm: string;
  is_active: boolean;
  horizon_cycles: number | null;
  params: Record<string, unknown>;
  risk_policy: Record<string, number | string> | null;
  checksum: string;
  trained_at: string;
  metrics: Record<string, Record<string, number>>;
}

export interface ModelPerformance {
  models: ModelInfo[];
  training: Record<string, unknown>;
}

export interface Report {
  id: string;
  report_type: string;
  status: "QUEUED" | "RUNNING" | "DONE" | "FAILED" | "EXPIRED";
  params: Record<string, string | null>;
  row_count: number | null;
  error: string | null;
  created_at: string;
  completed_at: string | null;
  expires_at: string | null;
  download_url: string | null;
}

export interface User {
  id: string;
  email: string;
  full_name: string;
  active: boolean;
  roles: Role[];
  facility_ids: string[];
  created_at: string;
}

export interface AuditEntry {
  id: number;
  created_at: string;
  actor_id: string | null;
  actor_name: string | null;
  facility_id: string | null;
  entity_type: string;
  entity_id: string;
  action: string;
  metadata: Record<string, unknown>;
  request_id: string | null;
}

export interface FailedJob {
  id: string;
  task_name: string;
  payload: Record<string, unknown>;
  error: string;
  attempts: number;
  created_at: string;
  replayed_at: string | null;
  replayable: boolean;
}

export interface LiveEvent {
  event_id: string;
  type: string;
  facility_id: string;
  at: string;
  equipment_id?: string;
  work_order_id?: string;
  alert_id?: string;
  cycle?: number;
  risk_level?: RiskLevel;
  severity?: string;
  status?: string;
  probability?: number;
  rul?: number;
  [key: string]: unknown;
}
