import { describe, expect, it } from "vitest";
import { keys } from "./queries";
import { backoffMs, staleKeys } from "./useLive";

describe("live update routing", () => {
  it("invalidates the views an event can change", () => {
    expect(staleKeys({ type: "work_order.updated" })).toEqual(expect.arrayContaining([keys.workOrders, keys.schedule, keys.analytics]));
    expect(staleKeys({ type: "prediction.created" })).toEqual(expect.arrayContaining([keys.predictions, keys.equipment]));
    expect(staleKeys({ type: "alert.updated" })).toContain(keys.alerts);
    expect(staleKeys({ type: "ready" as never })).toEqual([]);
  });

  it("backs off exponentially and caps at 30 seconds", () => {
    expect(backoffMs(0)).toBe(1000);
    expect(backoffMs(3)).toBe(8000);
    expect(backoffMs(10)).toBe(30_000);
  });
});
