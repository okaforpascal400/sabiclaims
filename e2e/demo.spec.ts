import { type Page, expect, test } from "@playwright/test";

// A visitor to the public demo, signed in by its own address as the view-only guest,
// asking the demo's Copilot, whose stand-in starts late and writes an answer that
// tries to reach another site.

test.use({ storageState: { cookies: [], origins: [] } });

const QUESTION = "What needs a handler today?";

const sidebar = (page: Page) =>
  page.getByRole("complementary", { name: "Copilot" });

async function openTheDemo(page: Page) {
  await page.goto("/demo");
  await expect(sidebar(page)).toBeVisible();
}

test("a visitor asks the demo's Copilot, which warms up, answers and links nowhere else", async ({
  page,
}) => {
  const elsewhere: string[] = [];
  page.on("request", (request) => {
    if (request.url().includes("example.com")) elsewhere.push(request.url());
  });
  await openTheDemo(page);
  const copilot = sidebar(page);
  await expect(
    copilot.getByText("10 messages left in this demo"),
  ).toBeVisible();
  await copilot.getByRole("button", { name: QUESTION }).click();
  await expect(
    copilot.getByText("Warming up, about 30 seconds..."),
  ).toBeVisible();
  await expect(copilot.getByText(`You asked: ${QUESTION}`)).toBeVisible();
  await expect(copilot.getByText("9 messages left in this demo")).toBeVisible();
  await expect(copilot.getByRole("link")).toHaveText(["CLM-1009"]);
  await expect(copilot.locator("img")).toHaveCount(0);
  expect(elsewhere).toEqual([]);
});

test("another visitor sees nothing of the first one's conversation", async ({
  page,
  browser,
}) => {
  await openTheDemo(page);
  const box = sidebar(page).getByRole("textbox", { name: "Ask the Copilot" });
  await box.fill("My own question");
  await box.press("Enter");
  await expect(
    sidebar(page).getByText("My own question", { exact: true }),
  ).toBeVisible();

  const other = await browser.newPage({
    storageState: { cookies: [], origins: [] },
  });
  await openTheDemo(other);
  await sidebar(other)
    .getByRole("button", { name: "Earlier conversations" })
    .click();
  await expect(sidebar(other).getByText(/No conversations yet/)).toBeVisible();
  await expect(sidebar(other).getByText("My own question")).toHaveCount(0);
  await other.close();
});
