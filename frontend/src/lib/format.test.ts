import { describe, expect, it } from "vitest";
import { fmtNum, fmtPct, fmtRelative, fromLocalInput, titleCase, toLocalInput } from "./format";

describe("format helpers", () => {
  it("formats percentages and treats missing values as a dash", () => {
    expect(fmtPct(0.8642, 1)).toBe("86.4%");
    expect(fmtPct(1)).toBe("100%");
    expect(fmtPct(null)).toBe("—");
    expect(fmtPct(undefined)).toBe("—");
  });

  it("formats numbers with fixed digits", () => {
    expect(fmtNum(null)).toBe("—");
    expect(fmtNum(13.649, 2).replace(/[^\d.]/g, "")).toBe("13.65");
  });

  it("turns enum values into title case", () => {
    expect(titleCase("UNDER_REVIEW")).toBe("Under Review");
    expect(titleCase("work_orders")).toBe("Work Orders");
  });

  it("describes relative time in the right unit", () => {
    const now = Date.parse("2026-12-20T12:00:00Z");
    expect(fmtRelative("2026-12-20T11:58:00Z", now)).toMatch(/2 minutes ago/);
    expect(fmtRelative("2026-12-23T12:00:00Z", now)).toMatch(/in 3 days/);
    expect(fmtRelative(null, now)).toBe("—");
  });

  it("round-trips datetime-local values through ISO", () => {
    const local = "2026-12-21T09:30";
    expect(toLocalInput(fromLocalInput(local))).toBe(local);
  });
});
