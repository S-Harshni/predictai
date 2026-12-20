import { describe, expect, it } from "vitest";
import type { Me } from "../api/types";
import { can, isAdmin, isTechnicianOnly, transitionLabel } from "./permissions";

const user = (roles: Me["roles"], permissions: string[]): Me => ({ id: "u", email: "u@predictai.example", full_name: "U", org_id: "o", roles, permissions, facilities: [] });

describe("permission hints", () => {
  it("checks permissions from the session, not the role name", () => {
    const tech = user(["TECHNICIAN"], ["work_orders.execute", "parts.consume"]);
    expect(can(tech, "work_orders.execute")).toBe(true);
    expect(can(tech, "work_orders.approve")).toBe(false);
    expect(can(null, "assets.read")).toBe(false);
  });

  it("identifies technician-only and admin users", () => {
    expect(isTechnicianOnly(user(["TECHNICIAN"], []))).toBe(true);
    expect(isTechnicianOnly(user(["TECHNICIAN", "MANAGER"], []))).toBe(false);
    expect(isTechnicianOnly(null)).toBe(false);
    expect(isAdmin(user(["ADMIN"], []))).toBe(true);
  });

  it("labels transitions by their meaning", () => {
    expect(transitionLabel("CREATED", "APPROVED")).toBe("Approve");
    expect(transitionLabel("UNDER_REVIEW", "IN_PROGRESS")).toBe("Return to technician");
    expect(transitionLabel("ASSIGNED", "ASSIGNED")).toBe("Reassign / reschedule");
    expect(transitionLabel("UNDER_REVIEW", "COMPLETED")).toBe("Close order");
  });
});
