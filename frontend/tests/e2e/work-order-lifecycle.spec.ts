import { expect, test, type Browser, type Page } from "@playwright/test";

// Seeded demo accounts (scripts/seed.py). The password comes from SEED_DEMO_PASSWORD, as in the seed.
const PASSWORD = process.env.SEED_DEMO_PASSWORD ?? "PredictAI-demo-2026";
const MANAGER = "manager.north@predictai.example";
const TECHNICIAN = "tech.maya@predictai.example";

async function signIn(browser: Browser, email: string): Promise<Page> {
  const context = await browser.newContext();
  const page = await context.newPage();
  await page.goto("/login");
  await page.getByLabel("Email").fill(email);
  await page.getByLabel("Password").fill(PASSWORD);
  await page.getByRole("button", { name: "Sign in" }).click();
  await expect(page.getByRole("button", { name: "Sign out" })).toBeVisible();
  return page;
}

const localInput = (d: Date) => {
  const pad = (n: number) => String(n).padStart(2, "0");
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}T${pad(d.getHours())}:${pad(d.getMinutes())}`;
};

async function openWorkOrders(page: Page): Promise<number> {
  const stat = page.getByRole("group", { name: "Open work orders" });
  await expect(stat).toBeVisible();
  return Number((await stat.locator("div").nth(1).innerText()).trim());
}

test("manager assigns, technician completes, manager closes, dashboard updates live", async ({ browser }) => {
  const manager = await signIn(browser, MANAGER);
  const title = `E2E filter swap ${Date.now()}`;

  // Manager raises a work order from an asset page.
  await manager.goto("/assets?q=EQ-106");
  await manager.getByRole("link", { name: "EQ-106" }).click();
  await manager.getByRole("button", { name: "Create work order" }).click();
  const create = manager.getByRole("dialog");
  await create.getByLabel("Title").fill(title);
  await create.getByLabel("Reason").fill("Scheduled filter replacement found during walkaround");
  await create.getByRole("button", { name: "Create work order" }).click();
  await expect(manager.getByRole("heading", { name: new RegExp(title) })).toBeVisible();
  const orderUrl = manager.url();

  // Approve, then book the technician in a slot unique to this run.
  await manager.getByRole("button", { name: "Approve", exact: true }).click();
  await manager.getByRole("dialog").getByRole("button", { name: "Approve" }).click();
  await expect(manager.getByText("Approved", { exact: true }).first()).toBeVisible();

  await manager.getByRole("button", { name: "Assign", exact: true }).click();
  const assign = manager.getByRole("dialog");
  await assign.getByLabel("Technician").selectOption({ label: "Maya Chen" });
  const start = new Date(Date.now() + (3 + Math.floor(Math.random() * 300)) * 86_400_000);
  start.setHours(Math.floor(Math.random() * 20), 0, 0, 0);
  await assign.getByLabel("Start").fill(localInput(start));
  await assign.getByLabel("End").fill(localInput(new Date(start.getTime() + 2 * 3_600_000)));
  await assign.getByRole("button", { name: "Assign" }).click();
  await expect(manager.getByRole("dialog")).toBeHidden();
  await expect(manager.getByText("Maya Chen").first()).toBeVisible();

  // Technician sees the order, starts it and submits the repair.
  const tech = await signIn(browser, TECHNICIAN);
  await tech.goto(orderUrl);
  await tech.getByRole("button", { name: "Start work" }).click();
  await tech.getByRole("dialog").getByRole("button", { name: "Start work" }).click();
  await expect(tech.getByText("In Progress", { exact: true }).first()).toBeVisible();
  await tech.getByRole("button", { name: "Submit for review" }).click();
  const submit = tech.getByRole("dialog");
  await submit.getByLabel("Repair notes").fill("Replaced fuel filter element; leak check passed.");
  await submit.getByLabel("Labor hours").fill("1.5");
  await submit.getByRole("button", { name: "Submit for review" }).click();
  await expect(tech.getByText("Under Review", { exact: true }).first()).toBeVisible();

  // Manager keeps the dashboard open in a second tab while closing the order.
  const dashboard = await manager.context().newPage();
  await dashboard.goto("/");
  const before = await openWorkOrders(dashboard);

  await manager.goto(orderUrl);
  await manager.getByRole("button", { name: "Close order" }).click();
  await manager.getByRole("dialog").getByLabel("Review notes").fill("Verified.");
  await manager.getByRole("dialog").getByRole("button", { name: "Close order" }).click();
  await expect(manager.getByText("Completed", { exact: true }).first()).toBeVisible();

  // The live event refreshes the open dashboard without a reload.
  await expect.poll(() => openWorkOrders(dashboard), { timeout: 15_000 }).toBe(before - 1);
  await expect(dashboard.getByTestId("connection-state")).toContainText("Live");
});
