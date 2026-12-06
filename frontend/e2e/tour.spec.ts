import { expect, test } from "@playwright/test";
import { newSession, signIn } from "./helpers";

test.describe("first-run tour", () => {
  // a browser that has never seen the tour
  test.use({ storageState: { cookies: [], origins: [] } });

  test("starts on the first visit, walks every step and doesn't come back", async ({ page }) => {
    const session = await newSession("tour");
    await signIn(page, session);
    await page.goto("/");

    const tour = page.getByRole("dialog", { name: "Welcome to KnowledgeFlow" });
    await expect(tour).toBeVisible();
    await expect(tour).toContainText("Step 1 of 11");
    await page.getByRole("button", { name: "Start the tour" }).click();

    // step 2 highlights the workspace switcher
    await expect(page.getByRole("dialog", { name: "Pick a workspace" })).toBeVisible();
    // arrow keys move forward and back
    await page.keyboard.press("ArrowRight");
    await expect(page.getByRole("dialog", { name: "Start by adding documents" })).toBeVisible();
    await page.keyboard.press("ArrowLeft");
    await expect(page.getByRole("dialog", { name: "Pick a workspace" })).toBeVisible();

    for (let i = 0; i < 9; i++) await page.getByRole("button", { name: "Next" }).click();
    const last = page.getByRole("dialog", { name: "You're ready" });
    await expect(last).toContainText("Step 11 of 11");
    await page.getByRole("button", { name: "Finish" }).click();
    await expect(page.getByTestId("kf-tour")).toHaveCount(0);

    await page.reload();
    await expect(page.getByRole("heading", { name: "Dashboard" })).toBeVisible();
    await page.waitForTimeout(1200);
    await expect(page.getByTestId("kf-tour")).toHaveCount(0);
  });

  test("Esc skips it, and it can be replayed from the sidebar and the dashboard", async ({ page }) => {
    const session = await newSession("tourskip");
    await signIn(page, session);
    await page.goto("/");
    await expect(page.getByTestId("kf-tour")).toBeVisible();
    await page.keyboard.press("Escape");
    await expect(page.getByTestId("kf-tour")).toHaveCount(0);

    await page.getByRole("button", { name: "Take the tour" }).first().click();
    await expect(page.getByRole("dialog", { name: "Welcome to KnowledgeFlow" })).toBeVisible();
    await page.getByRole("button", { name: "Skip tour" }).click();
    await expect(page.getByTestId("kf-tour")).toHaveCount(0);
  });
});

test.describe("shortcuts and tooltips", () => {
  test("g then a letter navigates, ? lists shortcuts, t switches the theme", async ({ page }) => {
    const session = await newSession("keys");
    await signIn(page, session);
    await page.goto("/");
    await expect(page.getByRole("heading", { name: "Dashboard" })).toBeVisible();

    await page.keyboard.press("g");
    await page.keyboard.press("c");
    await expect(page).toHaveURL(/\/chat$/);
    await expect(page.getByRole("heading", { level: 1 })).toContainText("Chat");

    await page.keyboard.press("g");
    await page.keyboard.press("d");
    await expect(page).toHaveURL(/\/documents$/);

    // typing in a field never triggers shortcuts
    await page.keyboard.press("g");
    await page.keyboard.press("q");
    await expect(page).toHaveURL(/\/query$/);
    await page.keyboard.press("/");
    const question = page.locator("main textarea").first();
    await expect(question).toBeFocused();
    await page.keyboard.type("g c t ?");
    await expect(page).toHaveURL(/\/query$/);
    await expect(question).toHaveValue("g c t ?");
    await question.blur();

    await page.keyboard.press("?");
    const dialog = page.getByRole("dialog", { name: "Keyboard shortcuts" });
    await expect(dialog).toBeVisible();
    await expect(dialog).toContainText("Knowledge graph");
    await page.keyboard.press("Escape");
    await expect(dialog).toHaveCount(0);

    // the sidebar's theme switch follows the shortcut (light -> dark -> system)
    const toggle = page.locator("aside [data-theme-choice]").first();
    const before = await toggle.getAttribute("data-theme-choice");
    await page.keyboard.press("t");
    await expect(toggle).not.toHaveAttribute("data-theme-choice", before ?? "");
    const saved = await page.evaluate(() => localStorage.getItem("kf_theme"));
    await expect(toggle).toHaveAttribute("data-theme-choice", saved ?? "");
  });

  test("sidebar items show a tooltip with what the page does and its shortcut", async ({ page }) => {
    const session = await newSession("tips");
    await signIn(page, session);
    await page.goto("/");
    const nav = page.getByRole("navigation", { name: "Main" });
    await nav.getByRole("link", { name: "Agent", exact: true }).hover();
    const tip = page.getByRole("tooltip");
    await expect(tip).toBeVisible();
    await expect(tip).toContainText("Picks the right tool");
    await expect(tip).toContainText("then");
    await page.mouse.move(900, 600);
    await expect(tip).toHaveCount(0);
  });
});
