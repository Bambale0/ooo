import { test, expect } from "@playwright/test";

const id = "gpt-image-2.5-sunburst";
const instruction = "# Интеграция " + id + "\nPOST /v1/images/generations\n" + "A".repeat(220);
const model = {
  id, name: "GPT Image 2.5 Sunburst", category: "image", public: true, endpoint: "/v1/images/generations",
  details: ["Проверенный параметр"], agentInstructions: instruction,
  examples: [{ method: "POST /v1/images/generations", body: { model: id, prompt: "test" } }],
};
const data = { apiBaseUrl: "https://example.test", docsUrl: "/docs", balanceDisplay: "420.75 ₽",
  models: [{ id, name: model.name, category: "image" }], model };

test.beforeEach(async ({ page }) => {
  await page.route("**/cabinet/integration-data*", async route => {
    const selected = new URL(route.request().url()).searchParams.get("model");
    await route.fulfill({ json: { ...data, model: selected ? model : null } });
  });
});

test("shows backend data and functional download/navigation links", async ({ page }) => {
  await page.goto("/cabinet-ui/?model=" + id);
  await expect(page.getByRole("heading", { name: model.name })).toBeVisible();
  await expect(page.getByTestId("balance")).toHaveText("420.75 ₽");
  await expect(page.getByRole("link", { name: "Скачать PDF" })).toHaveAttribute("href", "/cabinet?section=integration&model=" + id + "&format=pdf");
  await expect(page.getByRole("link", { name: "Скачать Markdown" })).toHaveAttribute("href", "/cabinet?section=integration&model=" + id + "&format=agent");
  await page.route("**/cabinet?section=playground*", route => route.fulfill({ body: "playground" }));
  await page.getByRole("button", { name: "Попробовать модель" }).click();
  await expect(page).toHaveURL(new RegExp("section=playground&model=" + id));
});

test("copies the exact server instruction", async ({ page, context }) => {
  await context.grantPermissions(["clipboard-read", "clipboard-write"]);
  await page.goto("/cabinet-ui/?model=" + id);
  await page.getByRole("button", { name: "Скопировать инструкцию" }).click();
  await expect(page.getByRole("button", { name: "Скопировано" })).toBeVisible();
  expect(await page.evaluate(() => navigator.clipboard.readText())).toBe(instruction);
});

test("mobile navigation, long code and reduced motion", async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await page.emulateMedia({ reducedMotion: "reduce" });
  await page.goto("/cabinet-ui/?model=" + id);
  await expect(page.getByRole("heading", { name: model.name })).toBeVisible();
  await expect(page.locator(".cult-cursor")).not.toBeVisible();
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(390);
  await page.getByRole("button", { name: "Открыть меню" }).click();
  await expect(page.getByRole("link", { name: "API-ключи" })).toBeVisible();
  await page.getByRole("button", { name: "Закрыть меню" }).click();
  await expect(page.getByRole("link", { name: "API-ключи" })).not.toBeVisible();
});

test("directory search and session expiry", async ({ page }) => {
  await page.goto("/cabinet-ui/");
  await expect(page.getByRole("link", { name: new RegExp(model.name) })).toBeVisible();
  await page.getByRole("searchbox").fill("no matching model");
  await expect(page.getByText("Нет доступных моделей по этому запросу.")).toBeVisible();
  await page.route("**/cabinet/integration-data*", route => route.fulfill({ status: 401, json: {} }));
  await page.goto("/cabinet-ui/?model=" + id);
  await expect(page.getByRole("link", { name: "Войти", exact: true })).toBeVisible();
});
