import { test, expect } from "@playwright/test";

const data = { apiBaseUrl: "https://example.test", docsUrl: "/docs", balanceDisplay: "420.75 ₽",
  models: [{ id: "test-image", name: "Test Image", category: "image" }], model: null };

// Simulate media events, not actual media decoding. Real media playback on
// Chromium/WebKit is a separate release verification gate.
test.beforeEach(async ({ page }) => {
  await page.addInitScript(() => {
    Object.defineProperty(HTMLMediaElement.prototype, "play", { configurable: true, value: () => Promise.resolve() });
  });
  await page.route("**/ui/studio-opening.mp4", async route => {
    // A held request prevents browser decode/error from racing controlled events.
    await new Promise<void>(resolve => { route.request().frame().page().once("close", () => resolve()); });
    await route.abort().catch(() => undefined);
  });
  await page.route("**/cabinet/integration-data*", route => route.fulfill({ json: data }));
});

test("fast data does not dismiss the opening before ended", async ({ page }) => {
  const response = page.waitForResponse("**/cabinet/integration-data*");
  await page.goto("/cabinet-ui/telegram/", { waitUntil: "domcontentloaded" });
  await response;
  const video = page.getByTestId("studio-opening-video");
  await expect(video).toBeVisible();
  await expect(page.getByTestId("studio-opening")).toBeVisible();
  await expect(page.locator(".studio-shell")).toHaveAttribute("data-revealed", "false");
  await video.dispatchEvent("ended");
  await expect(page.getByTestId("studio-opening")).toHaveCount(0);
  await expect(page.getByTestId("balance")).toHaveText("420.75 ₽");
});

test("ended retains opening until slow initial data settles", async ({ page }) => {
  let release!: () => void;
  const held = new Promise<void>(resolve => { release = resolve; });
  await page.route("**/cabinet/integration-data*", async route => {
    await held;
    await route.fulfill({ json: data });
  });
  await page.goto("/cabinet-ui/telegram/", { waitUntil: "domcontentloaded" });
  await page.getByTestId("studio-opening-video").dispatchEvent("ended");
  await expect(page.getByTestId("studio-opening")).toHaveAttribute("data-phase", "ended");
  release();
  await expect(page.getByTestId("balance")).toBeVisible();
  await expect(page.getByTestId("studio-opening")).toHaveCount(0);
});

test("media error falls back; reduced motion avoids video", async ({ page }) => {
  await page.goto("/cabinet-ui/telegram/", { waitUntil: "domcontentloaded" });
  await page.getByTestId("studio-opening-video").dispatchEvent("error");
  await expect(page.getByTestId("balance")).toBeVisible();
  await page.emulateMedia({ reducedMotion: "reduce" });
  await page.reload({ waitUntil: "domcontentloaded" });
  await expect(page.getByTestId("balance")).toBeVisible();
  await expect(page.getByTestId("studio-opening-video")).toHaveCount(0);
});

test("internal navigation does not replay; reload plays again", async ({ page }) => {
  await page.route("**/cabinet/workspace-data*", route => route.fulfill({ json: {
    section: "activity", docsUrl: "/docs", balanceDisplay: "420.75 ₽",
    usage: {days:30, requests:0, completed:0, failed:0, spent:"0.00", daily:[], models:[]}
  }}));
  await page.goto("/cabinet-ui/telegram/", { waitUntil: "domcontentloaded" });
  await page.getByTestId("studio-opening-video").dispatchEvent("ended");
  await page.getByRole("navigation", {name:"Разделы личного кабинета"}).getByRole("link",{name:"Аналитика",exact:true}).click();
  await expect(page.getByRole("heading",{name:"Аналитика"})).toBeVisible();
  await expect(page).toHaveURL(/cabinet-ui\/telegram\/\?section=activity/);
  await expect(page.getByTestId("studio-opening")).toHaveCount(0);
  await page.reload({waitUntil:"domcontentloaded"});
  await expect(page.getByTestId("studio-opening-video")).toBeVisible();
  await page.getByTestId("studio-opening-video").dispatchEvent("ended");
  await expect(page.getByRole("heading",{name:"Аналитика"})).toBeVisible();
});


test("ordinary browser cabinet never requests the Telegram opening", async ({ page }) => {
  const studioMedia: string[] = [];
  page.on("request", request => {
    if (request.url().endsWith("/ui/studio-opening.mp4")) studioMedia.push(request.url());
  });
  await page.goto("/cabinet-ui/", { waitUntil: "domcontentloaded" });
  await expect(page.getByTestId("balance")).toBeVisible();
  await expect(page.getByTestId("studio-opening")).toHaveCount(0);
  await expect(page.locator(".studio-dashboard")).toHaveCount(0);
  expect(studioMedia).toEqual([]);
});
