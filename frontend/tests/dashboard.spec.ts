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


test("workspace views share the React navigation and use real data contracts at notebook widths", async ({ page }) => {
  const request = { id: "request-123456", model: "test-model", status: "completed", amount: "18.50", createdAt: new Date().toISOString() };
  const usage = { days: 30, requests: 1, completed: 1, failed: 0, spent: "18.50",
    daily: [{ date: new Date().toISOString().slice(0,10), requests: 1, spent: "18.50" }],
    models: [{ model: "test-model", requests: 1, spent: "18.50" }] };
  await page.route("**/cabinet/workspace-data*", route => {
    const params = new URL(route.request().url()).searchParams;
    const section = params.get("section");
    const shared = { section, docsUrl: "/docs", balanceDisplay: "420.75 ₽" };
    if (section === "overview") return route.fulfill({ json: { ...shared, usage, availableBalance: "420.75 ₽",
      activeKeys: 1, recent: [request], keys: [{name:"Production",prefix:"nrn_demo",active:true}] } });
    if (section === "activity") return route.fulfill({ json: { ...shared, usage: {...usage, days:Number(params.get("days") || "30")} } });
    if (section === "logs") return route.fulfill({ json: { ...shared, rows:[request], detail:null,
      total:1,page:1,pageSize:25,status:"",model:params.get("model") || "" } });
    return route.fulfill({ json: {...shared,rows:[{id:"ledger-1",createdAt:request.createdAt,type:"generation_charge",amount:"-18.50",balance:"420.75"}],
      total:1,page:1,pageSize:25,operation:""} });
  });
  for (const [width,height] of [[1280,720],[1366,768],[1440,900],[390,844]]) {
    await page.setViewportSize({width,height});
    await page.goto("/cabinet-ui/?section=overview");
    await expect(page.getByRole("heading",{name:"Обзор использования"})).toBeVisible();
    await expect(page.getByText("test-model",{exact:true})).toBeVisible();
    expect(await page.evaluate(()=>document.documentElement.scrollWidth)).toBeLessThanOrEqual(width);
  }
  await page.setViewportSize({width:1366,height:768});
  await page.goto("/cabinet-ui/?section=overview");
  await page.getByRole("navigation",{name:"Разделы личного кабинета"}).getByRole("link",{name:"Аналитика",exact:true}).click();
  await expect(page.getByRole("heading",{name:"Аналитика"})).toBeVisible();
  await page.getByRole("link",{name:"7 дней"}).click();
  await expect(page).toHaveURL(/days=7/);
  await expect(page.getByRole("link",{name:"7 дней"})).toHaveAttribute("aria-current","page");
  await page.getByRole("navigation",{name:"Разделы личного кабинета"}).getByRole("link",{name:"Запросы",exact:true}).click();
  await expect(page.getByRole("heading",{name:"Журнал запросов"})).toBeVisible();
  await page.getByRole("searchbox").fill("test-model");
  await page.getByRole("button",{name:"Применить"}).click();
  await expect(page).toHaveURL(/model=test-model/);
  await page.getByRole("navigation",{name:"Разделы личного кабинета"}).getByRole("link",{name:"История операций"}).click();
  await expect(page.getByRole("heading",{name:"Операции по балансу"})).toBeVisible();
  await expect(page.getByText("-18,50 ₽",{exact:true})).toBeVisible();
  await expect(page.getByRole("link",{name:"Обычная версия"})).toHaveAttribute("href",/section=ledger.*ui=classic/);
});


test("native React tariff catalog keeps search, retail prices and mobile navigation", async ({ page }) => {
  const model = {id:"test-image",name:"Тестовая модель",category:"Изображение",tariffs:[{label:"Базовый тариф",price:"12.50 ₽",unit:"за результат"}]};
  await page.route("**/cabinet/workspace-data*", route => {
    const params = new URL(route.request().url()).searchParams;
    const search = params.get("q") || "";
    return route.fulfill({ json:{section:"models",docsUrl:"/docs",balanceDisplay:"420.75 ₽",search,
      models:!search || search === model.id ? [model] : []} });
  });
  await page.goto("/cabinet-ui/");
  await page.getByRole("navigation",{name:"Разделы личного кабинета"}).getByRole("link",{name:"Модели и тарифы"}).click();
  await expect(page.getByRole("heading",{name:"Модели и тарифы",exact:true})).toBeVisible();
  await expect(page.getByText("12.50 ₽",{exact:true})).toBeVisible();
  await page.getByRole("searchbox").fill("missing");
  await page.getByRole("button",{name:"Найти",exact:true}).click();
  await expect(page).toHaveURL(/section=models&q=missing/);
  await expect(page.getByText("Доступных моделей по запросу не найдено.")).toBeVisible();
  await expect(page.getByRole("link",{name:"Обычная версия"})).toHaveAttribute("href",/section=models.*q=missing.*ui=classic/);
  await page.getByRole("link",{name:"Сбросить",exact:true}).click();
  await expect(page.getByText("12.50 ₽",{exact:true})).toBeVisible();
  await page.setViewportSize({width:390,height:844});
  expect(await page.evaluate(()=>document.documentElement.scrollWidth)).toBeLessThanOrEqual(390);
});
