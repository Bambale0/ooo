import { test, expect } from "@playwright/test";

const pages = [
  "home", "home-en", "docs", "docs-en", "guide", "partners",
  "models", "price", "prices", "category-text", "category-image", "category-video",
  "profile-text", "profile-image", "profile-video", "profile-signed-in",
  "login", "signup", "auth-error", "admin-broadcasts",
  "cabinet-overview", "cabinet-playground", "cabinet-activity", "cabinet-logs",
  "cabinet-models", "cabinet-integration", "cabinet-integration-model", "cabinet-keys",
  "cabinet-credits", "cabinet-invoices", "cabinet-ledger", "cabinet-referrals",
  "cabinet-notifications", "cabinet-settings",
];

for (const name of pages) {
  for (const width of [1440, 390]) {
    test(`${name} / ${width}: shared visual system, real fonts, no horizontal overflow`, async ({ page }) => {
      await page.setViewportSize({ width, height: 900 });
      // Test fixtures are local and isolated. External OAuth widgets and other third-party traffic are not needed.
      await page.route("**/*", route => {
        if (new URL(route.request().url()).origin === "http://127.0.0.1:4174") return route.continue();
        return route.abort();
      });
      const response = await page.goto("/" + name + ".html");
      expect(response?.status()).toBe(200);
      await expect(page.locator('link[href="/ui/cult.css?v=1"]')).toHaveCount(1);
      const style = await page.evaluate(async () => {
        await document.fonts.load('500 30px "Cult Playfair"', "Нейроныч");
        await document.fonts.load('400 14px "Cult Inter"', "Нейроныч");
        await document.fonts.load('400 14px "Cult Mono"', "API");
        await document.fonts.ready;
        const root = getComputedStyle(document.documentElement);
        return {
          bg: getComputedStyle(document.body).backgroundColor,
          accent: root.getPropertyValue("--acid").trim(),
          font: getComputedStyle(document.body).fontFamily,
          fonts: ["Cult Playfair", "Cult Inter", "Cult Mono"].every(family =>
            [...document.fonts].some(font => font.family.replaceAll('"', "") === family && font.status === "loaded")),
          overflow: document.documentElement.scrollWidth,
        };
      });
      expect(style.bg).toBe("rgb(10, 10, 10)");
      expect(style.accent).toBe("#ccff00");
      expect(style.font).toContain("Cult Inter");
      expect(style.fonts).toBe(true);
      expect(style.overflow).toBeLessThanOrEqual(width);
      if (name.startsWith("cabinet-") || name === "admin-broadcasts") {
        expect(await page.locator(".topup-button").evaluate(el => getComputedStyle(el).backgroundColor)).toBe("rgb(204, 255, 0)");
        expect(await page.locator(".portal-brand").evaluate(el => getComputedStyle(el).fontFamily)).toContain("Cult Playfair");
      } else {
        const heading = page.locator("h1").first();
        await expect(heading).toBeVisible();
        expect(await heading.evaluate(el => getComputedStyle(el).fontFamily)).toContain("Cult Playfair");
      }
      if (name === "cabinet-playground" || name === "profile-signed-in") {
        await expect(page.locator("#pg-app")).toBeVisible();
        await expect(page.locator("#pg-run")).toBeDisabled();
        expect(await page.locator("#pg-run").evaluate(el => getComputedStyle(el).backgroundColor)).toBe("rgb(204, 255, 0)");
        await page.locator("#pg-protocol").selectOption("images/edits");
        const references = page.locator("#pg-references");
        await expect(references.locator("input[type=file]")).toBeVisible();
        await references.locator("input[type=url]").fill("https://example.test/reference.png");
        await references.getByRole("button", { name: "Добавить ссылку" }).click();
        await expect(page.locator("#pg-request")).toContainText("https://example.test/reference.png");
        await references.getByRole("button", { name: "Удалить" }).click();
        await expect(page.locator("#pg-request")).not.toContainText("https://example.test/reference.png");
        expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(width);
      }
    });
  }
}
