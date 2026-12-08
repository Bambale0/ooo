import { readFileSync } from "node:fs";
import { expect, test } from "@playwright/test";

test("existing Telegram Login Widget callback returns to the same Studio WebView", async ({ page }) => {
  const target = "/cabinet-ui/telegram/";
  let authenticated = false;
  let reachedLogin = 0;
  await page.emulateMedia({ reducedMotion: "reduce" });
  await page.route("**/cabinet-ui/telegram/", async route => {
    if (authenticated) { await route.continue(); return; }
    await route.fulfill({
      contentType: "text/html",
      body: '<meta name="tg-login-csrf" content="local-challenge">' +
        '<meta name="tg-studio-login" content="true"><script src="/ui/cabinet.js" defer></script>',
    });
  });
  await page.route("**/ui/cabinet.js", route => route.fulfill({
    contentType: "application/javascript",
    body: readFileSync("../app/api/static/cabinet.js", "utf8"),
  }));
  await page.route("**/cabinet/telegram", async route => {
    expect(route.request().method()).toBe("POST");
    expect(route.request().postDataJSON()).toEqual({csrf: "local-challenge", id: 42});
    reachedLogin++;
    authenticated = true;
    await route.fulfill({json: {redirect: "/cabinet"}});
  });
  await page.route("**/cabinet/integration-data*", route => route.fulfill({
    json: { apiBaseUrl: "https://example.test", docsUrl: "/docs", balanceDisplay: "420.75 ₽", models: [], model: null },
  }));
  await page.goto(target);
  await page.waitForFunction(() => "NeironychTelegramAuth" in window);
  await page.evaluate(() => {
    const invoke = Reflect.get(window, "NeironychTelegramAuth");
    void invoke({id: 42});
  });
  await expect(page.getByTestId("balance")).toBeVisible();
  await expect(page).toHaveURL(/cabinet-ui\/telegram\/$/);
  expect(reachedLogin).toBe(1);
});

