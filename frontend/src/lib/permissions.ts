import type { Me, WorkOrderStatus } from "../api/types";

/** UI hints only: the API enforces every permission and scope on the server. */
export function can(user: Me | null, permission: string): boolean {
  return Boolean(user?.permissions.includes(permission));
}

export function isAdmin(user: Me | null): boolean {
  return Boolean(user?.roles.includes("ADMIN"));
}

export function isTechnicianOnly(user: Me | null): boolean {
  return Boolean(user && user.roles.length > 0 && user.roles.every((r) => r === "TECHNICIAN"));
}

export const TRANSITION_LABEL: Record<string, string> = {
  APPROVED: "Approve",
  ASSIGNED: "Assign",
  IN_PROGRESS: "Start work",
  UNDER_REVIEW: "Submit for review",
  COMPLETED: "Close order",
  CANCELLED: "Cancel",
};

/** Label for a transition from a given status (review rejection moves UNDER_REVIEW -> IN_PROGRESS). */
export function transitionLabel(from: WorkOrderStatus, to: string): string {
  if (from === "UNDER_REVIEW" && to === "IN_PROGRESS") return "Return to technician";
  if (from === "ASSIGNED" && to === "ASSIGNED") return "Reassign / reschedule";
  return TRANSITION_LABEL[to] ?? to;
}

export const OPEN_STATUSES: WorkOrderStatus[] = ["CREATED", "APPROVED", "ASSIGNED", "IN_PROGRESS", "UNDER_REVIEW"];
