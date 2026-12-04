import { expect, test } from "@playwright/test";

test("headed browser exposes Show Browser and resumes after takeover", async ({ page }) => {
  await page.route("**/wis-api/v1/browser/sessions/bsess_ui/show", async (route) => {
    await route.fulfill({ json: { status: "waiting_auth", live_view_url: "http://127.0.0.1:19090" } });
  });
  await page.route("**/wis-api/v1/browser/sessions/bsess_ui/resume", async (route) => {
    await route.fulfill({ json: { status: "running" } });
  });
  await page.goto("/dev/ui");

  await expect(page.getByRole("heading", { name: "Browser control fixture" })).toBeVisible();
  await expect(page.getByRole("button", { name: "Show Browser" })).toBeVisible();
  await page.getByRole("button", { name: "Show Browser" }).click();
  await expect(page.getByText("Human control active")).toBeVisible();
  await page.getByRole("button", { name: "Resume Automation" }).click();
  await expect(page.getByText("Automation resumed")).toBeVisible();
});

test("headless browser hides Show Browser", async ({ page }) => {
  await page.goto("/dev/ui?headless=true");

  await expect(page.getByRole("button", { name: "Show Browser" })).toHaveCount(0);
});
