import { readFileSync } from "node:fs";
import { expect, test } from "@playwright/test";

const base = "https://onboarding.test";
const path = "/cabinet/onboarding?lang=en";
const token = "A".repeat(32);

test("linked Telegram login preserves a private onboarding fragment through browser reload", async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  let signedIn = false;
  let loginPosts = 0;
  let resumePosts = 0;
  const errors: string[] = [];
  page.on("pageerror", error => errors.push(error.message));
  await page.route(base + "/ui/cabinet.js", route => route.fulfill({
    contentType: "application/javascript",
    body: readFileSync("../app/api/static/cabinet.js", "utf8"),
  }));
  await page.route(base + path, route => {
    expect(route.request().url()).not.toContain(token);
    const markup = signedIn
      ? '<h1>Get started</h1><p role="status" id="onboarding-link-status" data-csrf="cabinet-challenge"></p>'
      : '<h1>Sign in</h1><meta name="tg-login-csrf" content="login-challenge">';
    return route.fulfill({
      contentType: "text/html",
      body: markup + '<script src="/ui/cabinet.js" defer></script>',
    });
  });
  await page.route(base + "/cabinet/telegram", route => {
    loginPosts++;
    expect(route.request().postDataJSON()).toEqual({id: 42, csrf: "login-challenge"});
    signedIn = true;
    return route.fulfill({ json: { redirect: "/cabinet" } });
  });
  await page.route(base + "/cabinet/onboarding/resume-link", route => {
    resumePosts++;
    expect(new URLSearchParams(route.request().postData() || "").get("token")).toBe(token);
    expect(new URLSearchParams(route.request().postData() || "").get("csrf")).toBe("cabinet-challenge");
    expect(route.request().url()).not.toContain(token);
    expect(route.request().headers().referer || "").not.toContain(token);
    return route.fulfill({ json: {path} });
  });
  await page.goto(base + path + "#onb_" + token);
  await page.waitForFunction(() => "NeironychTelegramAuth" in window);
  await page.evaluate(() => { void Reflect.get(window, "NeironychTelegramAuth")({id: 42}); });
  await expect(page.getByRole("heading", {name: "Get started"})).toBeVisible();
  await expect.poll(() => resumePosts).toBe(1);
  await expect(page).toHaveURL(base + path);
  await page.reload();
  await expect(page.getByRole("heading", {name: "Get started"})).toBeVisible();
  expect(loginPosts).toBe(1);
  expect(resumePosts).toBe(1);
  expect(errors).toEqual([]);
});
