import { describe, expect, it } from "vitest";
import { buildQuery } from "./client";

describe("buildQuery", () => {
  it("drops empty values and repeats array parameters", () => {
    expect(buildQuery({ q: "EQ", status: ["CREATED", "APPROVED"], facility_id: undefined, risk_level: "", limit: 25 })).toBe("?q=EQ&status=CREATED&status=APPROVED&limit=25");
  });

  it("returns an empty string when nothing is set", () => {
    expect(buildQuery()).toBe("");
    expect(buildQuery({ q: undefined })).toBe("");
  });
});
