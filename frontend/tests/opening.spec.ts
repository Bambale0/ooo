import { test, expect } from "@playwright/test";

const data = { apiBaseUrl: "https://example.test", docsUrl: "/docs", balanceDisplay: "420.75 ₽",
  models: [{ id: "test-image", name: "Test Image", category: "image" }], model: null };

// Simulate media events, not actual media decoding. Real media playback on
// Chromium/WebKit is a separate release verification gate.
test.beforeEach(async ({ page }) => {
  await page.route("https://telegram.org/js/telegram-web-app.js", route => route.fulfill({ body: "" }));
  await page.route("**/cabinet-ui/telegram/session", route => route.fulfill({ json: { authenticated: true } }));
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
  await page.goto("/cabinet-ui/telegram/?section=integration", { waitUntil: "domcontentloaded" });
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
  await page.goto("/cabinet-ui/telegram/?section=integration", { waitUntil: "domcontentloaded" });
  await page.getByTestId("studio-opening-video").dispatchEvent("ended");
  await expect(page.getByTestId("studio-opening")).toHaveAttribute("data-phase", "ended");
  release();
  await expect(page.getByTestId("balance")).toBeVisible();
  await expect(page.getByTestId("studio-opening")).toHaveCount(0);
});

test("media error falls back; reduced motion avoids video", async ({ page }) => {
  await page.goto("/cabinet-ui/telegram/?section=integration", { waitUntil: "domcontentloaded" });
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
  await page.goto("/cabinet-ui/telegram/?section=integration", { waitUntil: "domcontentloaded" });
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


test("mobile Studio opens overview and navigates action buttons without leaving Telegram", async ({ page }) => {
  await page.setViewportSize({width:390,height:844});
  const shared = {docsUrl:"/docs",balanceDisplay:"420.75 ₽"};
  await page.route("**/cabinet/workspace-data*", route => {
    const section = new URL(route.request().url()).searchParams.get("section");
    if (section === "overview") return route.fulfill({json:{...shared,section,availableBalance:"420.75 ₽",
      activeKeys:0,recent:[],keys:[],usage:{days:30,requests:0,completed:0,failed:0,spent:"0.00",daily:[],models:[]}}});
    if (section === "credits") return route.fulfill({json:{...shared,section,csrf:"test",notice:"",
      creditLimit:"0.00",availableBalance:"420.75 ₽",paymentEmail:"",methods:[],defaultMethod:"",idempotencyKey:"test",rows:[]}});
    return route.fulfill({json:{...shared,section:"models",models:[],search:""}});
  });
  await page.goto("/cabinet-ui/telegram/",{waitUntil:"domcontentloaded"});
  await page.getByTestId("studio-opening-video").dispatchEvent("ended");
  await expect(page.getByRole("heading",{name:"Обзор использования"})).toBeVisible();
  const tabs=page.getByRole("navigation",{name:"Быстрая навигация API Studio"});
  await expect(tabs.getByRole("link",{name:"Обзор"})).toHaveAttribute("aria-current","page");
  expect(await page.evaluate(()=>document.documentElement.scrollWidth)).toBeLessThanOrEqual(390);
  await page.getByRole("button",{name:"Пополнить"}).click();
  await expect(page).toHaveURL(/cabinet-ui\/telegram\/\?section=credits/);
  await expect(page.getByTestId("studio-opening")).toHaveCount(0);
  await tabs.getByRole("link",{name:"Модели"}).click();
  await expect(page.getByRole("heading",{name:"Модели и тарифы",exact:true})).toBeVisible();
  await expect(tabs.getByRole("link",{name:"Модели"})).toHaveAttribute("aria-current","page");
  await page.goBack();
  await expect(page).toHaveURL(/section=credits/);
  await expect(page.getByTestId("studio-opening")).toHaveCount(0);
});

test("model profile CTA keeps selected model inside Studio", async ({page}) => {
  const model = {id:"test-image",name:"Test Image",category:"image",endpoint:"/v1/images/generations",
    public:true,details:[],agentInstructions:"Test",examples:[]};
  await page.route("**/cabinet/integration-data*", route=>route.fulfill({json:{...data,model}}));
  await page.route("**/cabinet/workspace-data*", route=>route.fulfill({status:401,json:{}}));
  await page.goto("/cabinet-ui/telegram/?model=test-image",{waitUntil:"domcontentloaded"});
  await page.getByTestId("studio-opening-video").dispatchEvent("ended");
  await page.getByRole("button",{name:"Попробовать модель"}).click();
  await expect(page).toHaveURL(/cabinet-ui\/telegram\/\?section=playground&model=test-image/);
  await expect(page.getByTestId("studio-opening")).toHaveCount(0);
});
