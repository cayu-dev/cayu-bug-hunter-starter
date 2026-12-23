import { expect, test } from "@playwright/test";

/** THE AGENT'S OWN. The Bugs page, first before any hunt has finished and then with the example. */
test("the first page is the Bugs page, and says what this is and how to get a hunt", async ({ page }) => {
  await page.goto("/bugs");
  await expect(page).toHaveURL(/\/$/);
  await expect(page.getByRole("heading", { level: 1, name: "Bugs" })).toBeVisible();
  await expect(page.getByText("This is a template, and this shop is made up")).toBeVisible();
  await expect(page.getByText("No hunt has finished yet")).toBeVisible();
  await expect(page.getByRole("button", { name: "Hunt now" })).toBeEnabled();
});

test("what needs an answer comes first", async ({ page }) => {
  const claim = { file: "shop/cart.py", line: 1, happens: "It is wrong.", expected: "It is right.", reason: "I looked." };
  const hunt = {
    id: "one",
    at: "2030-01-01T00:00:00Z",
    repository: "example/shop",
    commit: "c".repeat(40),
    sample: false,
    folder: "shop",
    no_source: false,
    read: "All of it.",
    problem: null,
    not_asked_again: null,
    left_out: [],
    waiting: [],
    example: null,
    claims: [
      { ...claim, title: "Not a bug", status: "disproved" },
      { ...claim, title: "Answered", status: "proposed", answer: { status: "denied", reason: null, issue: null, refusal: null } },
      { ...claim, title: "A bug", status: "proposed", answer: { status: "pending_approval", reason: null, issue: null, refusal: null } },
    ],
  };
  await page.route("**/app/hunts*", (route) =>
    route.fulfill({ json: { hunts: [hunt], older: null, hunting: false, sample: false, waiting: 1, last: "one", problem: null } }),
  );
  await page.goto("/");
  await expect(page.getByText("1 bug waits for your answer")).toBeVisible();
  await expect(page.getByText("made up")).toHaveCount(0);
  await expect(page.locator("[data-slot=card-title]")).toHaveText(["A bug", "Answered", "Not a bug"]);
});

test("a repository without source files isn't one where nothing changed", async ({ page }) => {
  const hunt = {
    id: "one",
    at: "2030-01-01T00:00:00Z",
    repository: "example/shop",
    commit: "c".repeat(40),
    sample: false,
    folder: null,
    no_source: true,
    read: null,
    problem: null,
    not_asked_again: null,
    left_out: [],
    waiting: [],
    example: null,
    claims: [],
  };
  await page.route("**/app/hunts*", (route) =>
    route.fulfill({ json: { hunts: [hunt], older: null, hunting: false, sample: false, waiting: 0, last: "one", problem: null } }),
  );
  await page.goto("/");
  await expect(page.getByText("No source files found")).toBeVisible();
  await expect(page.getByText("It has no source files to hunt in.")).toBeVisible();
  await expect(page.getByText("Nothing changed")).toHaveCount(0);
  await expect(page.getByText("has been looked at")).toHaveCount(0);
});
