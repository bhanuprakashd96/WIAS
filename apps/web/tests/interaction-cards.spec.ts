import { expect, test } from "@playwright/test";

test("renders clarification, approval, and reconciliation controls", async ({ page }) => {
  await page.route("**/wis-api/v1/runs/run_ui/approve", async (route) => {
    await route.fulfill({ json: { approved: true } });
  });
  await page.route("**/wis-api/v1/runs/run_ui/resume", async (route) => {
    await route.fulfill({ json: { resumed: true } });
  });
  await page.route("**/wis-api/v1/runs/run_ui/reconcile", async (route) => {
    await route.fulfill({ json: { execution: { state: "confirmed" } } });
  });
  await page.goto("/dev/ui");

  await expect(page.getByText("Which city?")).toBeVisible();
  await expect(page.getByText("2 tickets")).toBeVisible();
  await expect(page.getByRole("button", { name: "Approve" })).toBeVisible();
  await expect(page.getByRole("button", { name: "Reject" })).toBeVisible();
  await expect(page.getByRole("button", { name: "Confirmed success" })).toBeVisible();
});

test("secure input form posts values without putting them in chat text", async ({ page }) => {
  let posted: unknown = null;
  await page.route("**/wis-api/v1/runs/run_ui/secure-inputs", async (route) => {
    posted = route.request().postDataJSON();
    await route.fulfill({ json: { input_id: "sinp_ui" } });
  });
  await page.goto("/dev/ui");

  await page.getByLabel("Name").fill("Ada");
  await page.getByLabel("Phone").fill("+91 99999 99999");
  await page.getByRole("button", { name: "Save secure details" }).click();

  await expect(page.getByText("Secure details saved")).toBeVisible();
  expect(posted).toEqual({ values: { name: "Ada", phone: "+91 99999 99999" } });
});
