import { readFileSync } from "node:fs";
import { expect, test } from "@playwright/test";

test("existing Telegram Login Widget callback returns to the same Studio WebView", async ({ page }) => {
  const target = "/cabinet-ui/telegram/";
  let authenticated = false;
  let reachedLogin = 0;
  await page.emulateMedia({ reducedMotion: "reduce" });
  await page.route("https://telegram.org/js/telegram-web-app.js", route => route.fulfill({ body: "" }));
  await page.route("**/cabinet-ui/telegram/session", route => route.fulfill({ json: { authenticated } }));
  await page.route("**/cabinet-ui/telegram/login/", async route => {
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
  let reachedOverview = 0;
  await page.route("**/cabinet/workspace-data*", route => {
    expect(authenticated).toBe(true);
    expect(route.request().method()).toBe("GET");
    expect(new URL(route.request().url()).searchParams.get("section")).toBe("overview");
    reachedOverview++;
    return route.fulfill({ json: {
      section: "overview", docsUrl: "/docs", balanceDisplay: "420.75 ₽", availableBalance: "420.75 ₽",
      activeKeys: 0, recent: [], keys: [],
      usage: {days:30, requests:0, completed:0, failed:0, spent:"0.00", daily:[], models:[]},
    }});
  });
  await page.goto(target + "login/");
  await page.waitForFunction(() => "NeironychTelegramAuth" in window);
  await page.evaluate(() => {
    const invoke = Reflect.get(window, "NeironychTelegramAuth");
    void invoke({id: 42});
  });
  await expect(page.getByRole("heading", {name: "Обзор использования"})).toBeVisible();
  await expect(page.getByTestId("balance")).toHaveText("420.75 ₽");
  await expect(page).toHaveURL(/cabinet-ui\/telegram\/$/);
  expect(reachedLogin).toBe(1);
  expect(reachedOverview).toBeGreaterThan(0);
});

