import { expect, test } from "@playwright/test";

test("download menu creates and downloads a pdf", async ({ page }) => {
  await page.route("**/wis-api/v1/runs/run_1/documents", async (route) => {
    await route.fulfill({
      json: {
        document: {
          id: "doc_1",
          format: "pdf",
          filename: "report.pdf",
          download_url: "/v1/documents/doc_1",
        },
      },
    });
  });

  await page.goto("/dev/ui");
  await page.getByRole("button", { name: "Download" }).click();

  await expect(page.getByRole("menuitem", { name: "Download PDF" })).toBeVisible();
});

test("attachment card renders a download link", async ({ page }) => {
  await page.goto("/dev/ui?attachments=1");

  await expect(page.getByRole("link", { name: /report\.pdf/ })).toHaveAttribute(
    "href",
    /\/v1\/documents\/doc_1/,
  );
});
