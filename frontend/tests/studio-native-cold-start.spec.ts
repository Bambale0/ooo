import { expect, test } from "@playwright/test";

const signed = "synthetic-webview-init-data-only";
const target = "/cabinet-ui/telegram/";
const overview = {
  section: "overview", docsUrl: "/docs", balanceDisplay: "420.75 ₽", availableBalance: "420.75 ₽",
  activeKeys: 0, recent: [], keys: [],
  usage: {days:30, requests:0, completed:0, failed:0, spent:"0.00", daily:[], models:[]},
};
const challenge = "fixture-only-csrf-challenge-for-test-client";

test("fresh native launch shows opening before response and requests private workspace only after sign-in", async ({ page }) => {
  let release!: () => void;
  const deferred = new Promise<void>(resolve => { release = resolve; });
  let admitted = false;
  let workspaceCalls = 0;
  let nativePosts = 0;
  await page.addInitScript(() => {
    Object.defineProperty(HTMLMediaElement.prototype, "play", { configurable: true, value: () => Promise.resolve() });
  });
  await page.route("https://telegram.org/js/telegram-web-app.js", route => route.fulfill({
    contentType: "application/javascript",
    body: "window.Telegram={WebApp:{initData:"+JSON.stringify(signed)+",ready(){},expand(){}}};",
  }));
  await page.route("**/ui/studio-opening.mp4", async route => {
    await new Promise<void>(resolve => { route.request().frame().page().once("close", () => resolve()); });
    await route.abort().catch(() => undefined);
  });
  await page.route("**/cabinet-ui/telegram/session", async route => {
    if (route.request().method() === "GET") return route.fulfill({ json: { authenticated: false, csrf: challenge } });
    expect(route.request().postDataJSON()).toEqual({ init_data: signed, csrf: challenge });
    nativePosts++;
    await deferred;
    admitted = true;
    return route.fulfill({ json: { authenticated: true } });
  });
  await page.route("**/cabinet/workspace-data*", route => {
    expect(admitted).toBe(true);
    workspaceCalls++;
    return route.fulfill({ json: overview });
  });
  await page.goto(target, { waitUntil: "domcontentloaded" });
  await expect(page.getByTestId("studio-opening-video")).toBeVisible();
  expect(workspaceCalls).toBe(0);
  await page.getByTestId("studio-opening-video").dispatchEvent("ended");
  await expect(page.getByText("Проверяем вход через Telegram…")).toBeVisible();
  expect(workspaceCalls).toBe(0);
  release();
  await expect(page.getByRole("heading", { name: "Обзор использования" })).toBeVisible();
  await expect(page.getByTestId("studio-opening")).toHaveCount(0);
  expect(workspaceCalls).toBeGreaterThan(0);
  expect(nativePosts).toBe(1);
});

test("network rejection shows Studio-only login recovery and retries safely", async ({ page }) => {
  let attempt = 0;
  await page.emulateMedia({ reducedMotion: "reduce" });
  await page.addInitScript((data) => {
    Reflect.set(window, "Telegram", { WebApp: { initData: data } });
  }, signed);
  await page.route("**/cabinet-ui/telegram/session", route => {
    if (route.request().method() === "GET") return route.fulfill({ json: { authenticated: false, csrf: challenge } });
    attempt++;
    if (attempt === 1) return route.abort("connectionreset");
    return route.fulfill({ json: { authenticated: true } });
  });
  await page.route("**/cabinet/workspace-data*", route => {
    expect(attempt).toBe(2);
    return route.fulfill({ json: overview });
  });
  await page.goto(target, { waitUntil: "domcontentloaded" });
  const recovery = page.getByTestId("studio-opening").getByRole("alert");
  await expect(recovery.getByRole("link", { name: "Войти вручную" })).toHaveAttribute("href", target + "login/");
  await recovery.getByRole("button", { name: "Повторить вход" }).click();
  await expect(page.getByRole("heading", { name: "Обзор использования" })).toBeVisible();
  expect(attempt).toBe(2);
});

