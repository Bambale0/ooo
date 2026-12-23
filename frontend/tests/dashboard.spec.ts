import { test, expect } from "@playwright/test";
import { readFile } from "node:fs/promises";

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


test("integration opens agent setup and downloads the selected model without a key", async ({ page, context }) => {
  await context.grantPermissions(["clipboard-read", "clipboard-write"]);
  await page.setViewportSize({ width: 390, height: 844 });
  const html = `<section class="agent-guides"><h2>Подключить AI-агента</h2>
    <div class="agent-model-selectors"><label>Модель Claude<select data-agent-model="messages">
      <option value="claude-sonnet-5-5">Sonnet</option><option value="claude-opus-5-5">Opus</option>
    </select></label></div><div class="agent-grid"><details class="agent-card" id="agent-claude-code">
    <summary><strong>Claude Code</strong><span>Windows · macOS · Linux</span></summary>
    <div class="agent-card-body"><div class="agent-copy"><div class="agent-copy-head">
      <button data-copy-target="agent-copy-1">Копировать</button>
      <button data-agent-download-target="agent-copy-1" data-agent-filename="neuronych-claude.cmd"
        data-agent-download-prefix="@echo off&#10;# POWERSHELL-SOURCE&#10;">Скачать</button>
      </div><pre><code id="agent-copy-1" data-agent-protocol="messages" data-agent-template="claude --model __MODEL__">claude --model claude-sonnet-5-5</code></pre>
    </div></div></details></div></section>`;
  await page.route("**/cabinet/integration-data*", route => route.fulfill({
    json: { ...data, model: null, agentGuidesHtml: html },
  }));
  await page.goto("/cabinet-ui/");
  await expect(page.getByRole("button", { name: "AI-агенты" })).toHaveAttribute("aria-pressed", "true");
  await page.getByText("Claude Code", { exact: true }).click();
  await page.getByLabel("Модель Claude").selectOption("claude-opus-5-5");
  await page.getByRole("button", { name: "Копировать", exact: true }).click();
  expect(await page.evaluate(() => navigator.clipboard.readText())).toBe("claude --model claude-opus-5-5");
  const downloadPromise = page.waitForEvent("download");
  await page.getByRole("button", { name: "Скачать", exact: true }).click();
  const download = await downloadPromise;
  expect(download.suggestedFilename()).toBe("neuronych-claude.cmd");
  expect(await readFile(await download.path(), "utf8")).toBe("@echo off\r\n# POWERSHELL-SOURCE\r\nclaude --model claude-opus-5-5\r\n");
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(390);
  await page.getByRole("button", { name: "API моделей" }).click();
  await expect(page.getByRole("searchbox")).toBeVisible();
  await expect(page.getByRole("link", { name: new RegExp(model.name) })).toBeVisible();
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


test("React account and billing use native secure forms and one-time key response", async ({ page }) => {
  const csrf = "test-csrf";
  const invoice = {id:"invoice-id",createdAt:"2026-12-01T10:00:00Z",method:"PayPal",amount:"1000.00",checkout:"$12.50 USD",status:"active",url:"https://app.lava.top/checkout",canCancel:false};
  const common = {docsUrl:"/docs",balanceDisplay:"420.75 ₽",csrf,notice:""};
  await page.route("**/cabinet/workspace-data*", route => {
    const section = new URL(route.request().url()).searchParams.get("section");
    const shared = {...common,section};
    if(section==="keys")return route.fulfill({json:{...shared,keys:[{id:"own-key",name:"Backend",prefix:"nrn_demo",active:true,createdAt:invoice.createdAt,webhookUrl:""}]}});
    if(section==="settings")return route.fulfill({json:{...shared,company:"Example",project:"API",partnerId:"partner",telegramId:"123",paymentEmail:"owner@example.org",yandexLinked:false,yandexAvailable:true}});
    if(section==="credits")return route.fulfill({json:{...shared,creditLimit:"0 ₽",availableBalance:"420.75 ₽",paymentEmail:"owner@example.org",methods:[{id:"lava_paypal",label:"PayPal (USD)"},{id:"lava_card",label:"Карты РФ"}],defaultMethod:"lava_card",idempotencyKey:"test-idempotency",rows:[invoice]}});
    return route.fulfill({json:{...shared,total:1,page:1,pageSize:25,status:"",rows:[invoice]}});
  });
  await page.route("**/cabinet/action", async route=>{
    const params=new URLSearchParams(route.request().postData()||"");
    expect(params.get("csrf")).toBe(csrf);
    if(params.get("action")==="create_key"){
      expect(params.get("name")).toBe("New backend");
      expect(route.request().headers()["accept"]).toBe("application/json");
      return route.fulfill({json:{apiKey:"nrn_one_time_test"}});
    }
    expect(params.get("action")).toBe("create_invoice");
    expect(params.get("payment_method")).toBe("lava_paypal");
    expect(params.get("requested_rub")).toBe("1000");
    expect(params.get("idempotency_key")).toBe("test-idempotency");
    return route.fulfill({status:303,headers:{location:"/cabinet-ui/?section=invoices"}});
  });
  await page.goto("/cabinet-ui/?section=keys");
  await page.getByLabel("Название ключа").fill("New backend");
  await page.getByRole("button",{name:"Создать ключ",exact:true}).click();
  await expect(page.getByTestId("new-api-key")).toHaveText("nrn_one_time_test");
  await page.getByRole("button",{name:"Готово",exact:true}).click();
  await expect(page.getByRole("heading",{name:"API-ключи",exact:true})).toBeVisible();
  await expect(page.getByTestId("new-api-key")).toHaveCount(0);
  await page.goto("/cabinet-ui/?section=settings");
  await expect(page.getByLabel("Email для чеков")).toHaveValue("owner@example.org");
  await expect(page.getByRole("button",{name:"Подключить Яндекс ID"})).toBeVisible();
  await page.goto("/cabinet-ui/?section=credits");
  await page.getByLabel("Способ оплаты").selectOption("lava_paypal");
  await expect(page.getByText("К оплате: $12.50 USD")).toBeVisible();
  await page.getByRole("button",{name:"Создать счёт",exact:true}).click();
  await expect(page.getByRole("heading",{name:"Счета",exact:true})).toBeVisible();
  await expect(page.getByRole("link",{name:"Оплатить"})).toHaveAttribute("href",invoice.url);
  await page.setViewportSize({width:390,height:844});
  expect(await page.evaluate(()=>document.documentElement.scrollWidth)).toBeLessThanOrEqual(390);
});


test("React referrals and inbox preserve links, attachments, unread state and escape message text", async ({page})=>{
  const common={docsUrl:"/docs",balanceDisplay:"420.75 ₽",page:1,pageSize:25,total:1,unreadCount:1};
  await page.route("**/cabinet/workspace-data*",route=>{
    const section=new URL(route.request().url()).searchParams.get("section");
    if(section==="referrals")return route.fulfill({json:{...common,section,code:"refcode",link:"https://t.me/demo?start=ref_refcode",invited:1,earned:"10 ₽",topupRate:"7%",developmentRate:"20%",rows:[]}});
    return route.fulfill({json:{...common,section,csrf:"csrf",rows:[{id:"recipient",title:"Новости API",publishedAt:"2026-12-01T10:00:00Z",read:false,test:false,parts:[{text:"<script>alert(1)</script>"},{text:"Документация",url:"https://example.com/docs"}],button:null,attachments:[{id:"attachment",name:"report.pdf",contentType:"application/pdf"}]}]}});
  });
  await page.goto("/cabinet-ui/?section=referrals");
  await expect(page.getByRole("heading",{name:"Партнёрская программа",exact:true})).toBeVisible();
  await expect(page.getByText("https://t.me/demo?start=ref_refcode",{exact:true})).toBeVisible();
  await page.getByRole("navigation",{name:"Разделы личного кабинета"}).getByRole("link",{name:/Уведомления/}).click();
  await expect(page.getByRole("heading",{name:"Уведомления",exact:true})).toBeVisible();
  await expect(page.getByText("<script>alert(1)</script>",{exact:true})).toBeVisible();
  await expect(page.getByRole("link",{name:"report.pdf"})).toHaveAttribute("href","/cabinet/broadcast-files/attachment");
  await expect(page.locator("form[action='/cabinet/broadcast-read/recipient'] input[name='csrf']")).toHaveValue("csrf");
  await page.setViewportSize({width:390,height:844});
  expect(await page.evaluate(()=>document.documentElement.scrollWidth)).toBeLessThanOrEqual(390);
});


test("React playground requires quote, invalidates on edits, and preserves idempotency on explicit retry",async({page})=>{
  const model={id:"test-image",name:"Test image",category:"image",protocols:["images/generations"],default_protocol:"images/generations",controls:{n:{max:1},aspect_ratios:["1:1"],default_aspect_ratio:"1:1",references:{images:1}}};
  await page.route("**/cabinet/workspace-data*",route=>route.fulfill({json:{section:"playground",docsUrl:"/docs",balanceDisplay:"420.75 ₽",csrf:"test-csrf",scope:"partner",modelId:"",generationId:""}}));
  await page.route("**/cabinet/playground/catalog",route=>route.fulfill({json:{models:[model],keys:[{id:"key",name:"Backend"}]}}));
  let quoteId="",runs=0;
  await page.route("**/cabinet/playground/quote",route=>{
    const body=route.request().postDataJSON();expect(route.request().headers()["x-csrf-token"]).toBe("test-csrf");
    if(quoteId)expect(body.idempotency_key).toBe(quoteId);else quoteId=body.idempotency_key;
    return route.fulfill({json:{estimate_rub:"2.00",quote_token:"signed",expires_at:Math.floor(Date.now()/1000)+300,notice:"Оценка"}});
  });
  await page.route("**/cabinet/playground/run",route=>{
    runs++;const body=route.request().postDataJSON();expect(body.idempotency_key).toBe(quoteId);expect(body.body.prompt).toBe("Updated prompt");expect(body.quote_token).toBe("signed");
    return runs===1?route.fulfill({status:503,json:{detail:"temporary"}}):route.fulfill({json:{id:"request-1",data:[]}});
  });
  await page.route("**/cabinet/playground/results/*",route=>route.fulfill({json:{status:"completed",charge_rub:"2.00",response:{data:[]}}}));
  await page.goto("/cabinet-ui/?section=playground");
  const submit=page.getByRole("button",{name:"Отправить платный запрос"});
  await expect(submit).toBeDisabled();
  await page.getByLabel("Задание").fill("Initial prompt");
  await page.getByRole("button",{name:"Рассчитать стоимость"}).click();
  await expect(submit).toBeEnabled();
  await page.getByLabel("Задание").fill("Updated prompt");
  await expect(submit).toBeDisabled();
  await page.getByRole("button",{name:"Рассчитать стоимость"}).click();
  await expect(submit).toBeEnabled();await submit.click();
  await expect(page.getByText(/Результат запроса неизвестен/)).toBeVisible();
  await expect(page.getByLabel("Задание")).toBeDisabled();
  await expect(submit).toBeDisabled();await page.getByRole("button",{name:"Рассчитать стоимость"}).click();
  await expect(submit).toBeEnabled();await submit.click();
  await expect(page.getByText(/completed · request-1 · Списано 2.00/)).toBeVisible();
  expect(runs).toBe(2);
  await page.setViewportSize({width:390,height:844});expect(await page.evaluate(()=>document.documentElement.scrollWidth)).toBeLessThanOrEqual(390);
});


test("Image playground automatically selects edit with references and returns to generation without them",async({page})=>{
  const model={id:"nano-banana-3",name:"Nano Banana 3",category:"image",protocols:["images/generations","images/edits"],default_protocol:"images/generations",controls:{n:{max:4},resolutions:["1k","2k","4k"],default_resolution:"1k",aspect_ratios:["1:1","1:8","8:1"],default_aspect_ratio:"1:1",response_formats:["b64_json","url"],references:{images:14}}};
  await page.route("**/cabinet/workspace-data*",route=>route.fulfill({json:{section:"playground",docsUrl:"/docs",balanceDisplay:"420.75 ₽",csrf:"test-csrf",scope:"partner",modelId:"",generationId:""}}));
  await page.route("**/cabinet/playground/catalog",route=>route.fulfill({json:{models:[model],keys:[{id:"key",name:"Backend"}]}}));
  const requests:{protocol:string;body:{images?:{image_url:string}[];resolution:string;aspect_ratio:string}}[]=[];
  let uploads=0;
  await page.route("**/cabinet/playground/uploads",route=>route.fulfill({json:{url:"https://example.org/api/v1/media/playground/file-"+(++uploads),content_type:"image/jpeg"}}));
  await page.route("**/cabinet/playground/quote",route=>{
    requests.push(route.request().postDataJSON());
    return route.fulfill({json:{estimate_rub:"2.42",quote_token:"signed",expires_at:Math.floor(Date.now()/1000)+300,notice:"Оценка"}});
  });
  await page.goto("/cabinet-ui/?section=playground");
  const mode=page.getByLabel("Метод API"),submit=page.getByRole("button",{name:"Отправить платный запрос"});
  const quote=page.getByRole("button",{name:"Рассчитать стоимость"});
  await expect(mode).toHaveValue("images/auto");
  await expect(page.getByText("Изображения · до 14")).toBeVisible();
  await expect(page.getByLabel("Разрешение")).toHaveValue("1k");
  await page.getByLabel("Соотношение сторон").selectOption("1:8");
  await page.getByLabel("Задание").fill("Cup");
  await quote.click();await expect(submit).toBeEnabled();
  expect(requests[0].protocol).toBe("images/generations");
  expect(requests[0].body.images).toBeUndefined();
  await page.getByLabel("HTTPS-ссылка").fill("https://example.org/ref.jpg");
  await page.getByRole("button",{name:"Добавить ссылку"}).click();
  await expect(submit).toBeDisabled();
  await expect(page.getByText(/Метод запроса: \/v1\/images\/edits/)).toBeVisible();
  await page.locator("input[type=file]").setInputFiles([
    {name:"first.jpg",mimeType:"image/jpeg",buffer:Buffer.from("one")},
    {name:"second.jpg",mimeType:"image/jpeg",buffer:Buffer.from("two")},
  ]);
  await expect(page.getByText("Референсы загружены: 2.")).toBeVisible();
  await quote.click();await expect(submit).toBeEnabled();
  expect(requests[1].protocol).toBe("images/edits");
  expect(requests[1].body.images).toHaveLength(3);
  expect(requests[1].body.resolution).toBe("1k");
  expect(requests[1].body.aspect_ratio).toBe("1:8");
  await page.getByRole("button",{name:"Удалить first.jpg"}).click();
  await page.getByRole("button",{name:"Удалить second.jpg"}).click();
  await page.getByRole("button",{name:"Удалить example.org/ref.jpg"}).click();
  await expect(submit).toBeDisabled();
  await quote.click();await expect(submit).toBeEnabled();
  expect(requests[2].protocol).toBe("images/generations");
  expect(requests[2].body.images).toBeUndefined();
  await page.setViewportSize({width:390,height:844});
  expect(await page.evaluate(()=>document.documentElement.scrollWidth)).toBeLessThanOrEqual(390);
  await mode.selectOption("images/generations");
  await expect(page.locator("input[type=file]")).toHaveCount(0);
  await mode.selectOption("images/edits");
  await expect(page.locator("input[type=file]")).toBeVisible();
});


test("overview popup plays inline on a phone, dismisses once and keeps inbox history", async ({page})=>{
  await page.setViewportSize({width:375,height:667});
  const message={id:"popup-recipient",title:"Новая модель",publishedAt:"2026-12-01T10:00:00Z",
    read:false,test:false,parts:[{text:"<script>alert(1)</script>"}],button:null,
    attachments:[{id:"popup-video",name:"model.mp4",contentType:"video/mp4"}]};
  let reads=0, videoRequests=0;
  await page.route("**/cabinet/broadcast-files/popup-video",route=>{
    videoRequests++;
    return route.fulfill({status:200,contentType:"video/mp4",body:"fixture"});
  });
  await page.route("**/cabinet/broadcast-read/popup-recipient",route=>{
    expect(route.request().method()).toBe("POST");
    expect(route.request().headers().accept).toBe("application/json");
    expect(new URLSearchParams(route.request().postData()||"").get("csrf")).toBe("session-csrf");
    reads++;
    return route.fulfill({json:{ok:true}});
  });
  await page.route("**/cabinet/workspace-data*",route=>{
    const section=new URL(route.request().url()).searchParams.get("section");
    const shared={docsUrl:"/docs",balanceDisplay:"0 ₽",unreadCount:reads?0:1,section};
    if(section==="notifications")return route.fulfill({json:{...shared,csrf:"session-csrf",
      page:1,pageSize:25,total:1,rows:[{...message,read:Boolean(reads)}]}});
    return route.fulfill({json:{...shared,usage:{days:30,requests:0,completed:0,failed:0,spent:"0 ₽",daily:[],models:[]},
      availableBalance:"0 ₽",activeKeys:0,recent:[],keys:[],
      broadcastPopup:reads?null:{...message,csrf:"session-csrf"}}});
  });
  await page.goto("/cabinet-ui/?section=overview");
  const dialog=page.getByRole("dialog",{name:"Новая модель"});
  await expect(dialog).toBeVisible();
  await expect(dialog.getByText("<script>alert(1)</script>",{exact:true})).toBeVisible();
  const video=dialog.locator("video");
  await expect(video).toHaveAttribute("src","/cabinet/broadcast-files/popup-video");
  await expect(video).toHaveAttribute("preload","none");
  await expect(video).toHaveAttribute("playsinline","");
  const viewport=await dialog.boundingBox();
  expect(viewport?.width).toBeLessThanOrEqual(375);
  expect(viewport?.height).toBeLessThanOrEqual(667);
  expect(videoRequests).toBe(0);
  expect(reads).toBe(0);
  await page.keyboard.press("Escape");
  await expect(dialog).not.toBeVisible();
  await expect.poll(()=>reads).toBe(1);
  await page.reload();
  await expect(dialog).not.toBeVisible();
  await page.goto("/cabinet-ui/?section=notifications");
  await expect(page.getByRole("heading",{name:"Новая модель"})).toBeVisible();
  await expect(page.getByText("Прочитано",{exact:true})).toBeVisible();
  expect(reads).toBe(1);
});

test("English API keys preserve secure actions, one-time disclosure and errors", async ({page}) => {
  const keys = [{id:"test-key-id",name:"Backend",prefix:"nrn_demo",active:true,createdAt:"2026-12-01T10:00:00Z",webhookUrl:""}];
  await page.route("**/cabinet/workspace-data*", route => route.fulfill({json:{
    section:"keys",language:"en",docsUrl:"/docs",balanceDisplay:"420.75 ₽",csrf:"key-test-csrf",notice:"updated",keys,
  }}));
  let attempts = 0;
  await page.route("**/cabinet/action", route => {
    expect(route.request().method()).toBe("POST");
    expect(route.request().headers().accept).toBe("application/json");
    expect(new URLSearchParams(route.request().postData()||"").toString()).toBe(
      "csrf=key-test-csrf&action=create_key&name=Synthetic",
    );
    attempts++;
    return attempts===1 ? route.fulfill({status:503,json:{detail:"synthetic_backend_error"}})
      : route.fulfill({json:{apiKey:"nrn_synthetic_once"}});
  });
  await page.goto("/cabinet-ui/?section=keys&lang=en");
  await expect(page.getByRole("heading",{name:"API keys",exact:true})).toBeVisible();
  await expect(page.getByRole("status")).toHaveText("Changes saved");
  await expect(page.getByText("Webhook: Not configured")).toBeVisible();
  await page.getByText("Configure webhook").click();
  const webhook = page.getByRole("button",{name:"Save webhook"}).locator("..");
  await expect(webhook).toHaveAttribute("action","/cabinet/action");
  await expect(webhook.locator('input[name="action"]')).toHaveValue("set_webhook");
  page.once("dialog", async dialog=>{
    expect(dialog.message()).toBe("Revoke this API key? This cannot be undone.");
    await dialog.dismiss();
  });
  await page.getByRole("button",{name:"Revoke",exact:true}).click();
  await page.getByLabel("Key name").fill("Synthetic");
  await page.getByRole("button",{name:"Create key",exact:true}).click();
  await expect(page.getByRole("alert").filter({hasText:"Could not retrieve the new key. Check your key list before retrying."})).toBeVisible();
  await page.getByRole("button",{name:"Create key",exact:true}).click();
  await expect(page.getByTestId("new-api-key")).toHaveText("nrn_synthetic_once");
  await page.getByRole("button",{name:"Done",exact:true}).click();
  await expect(page.getByRole("heading",{name:"API keys",exact:true})).toBeVisible();
  await expect(page.getByTestId("new-api-key")).toHaveCount(0);
  expect(attempts).toBe(2);
});

test("English history keeps raw status filters, exact charges and locale for result links", async ({page}) => {
  const gen = {id:"7bbfc891-3a4f-4ef7-a6c3-51a7b0df13fc",model:"model-id",status:"completed",amount:"18.50",
    createdAt:"2026-12-01T10:00:00Z",finalizedAt:"2026-12-01T10:01:00Z",prompt:"<script>synthetic()</script>",
    mode:"text-to-video",resolution:"720p",duration:4};
  await page.route("**/cabinet/workspace-data*", route => {
    const params = new URL(route.request().url()).searchParams;
    expect(params.get("lang")).toBe("en");
    return route.fulfill({json:{section:"logs",docsUrl:"/docs",balanceDisplay:"420.75 ₽",
      total:26,page:1,pageSize:25,status:"completed",model:"model-id",rows:[gen],
      detail:params.get("generation")===gen.id?gen:null}});
  });
  await page.goto("/cabinet-ui/?section=logs&lang=en");
  await expect(page.getByRole("heading",{name:"Request history"})).toBeVisible();
  await expect(page.getByLabel("Status")).toHaveValue("completed");
  await expect(page.getByText("18,50 ₽",{exact:true})).toBeVisible();
  await expect(page.getByRole("link",{name:"Next"})).toHaveAttribute("href",/lang=en&page=2/);
  await page.getByRole("link",{name:/^7bbfc891/}).click();
  await expect(page.getByRole("link",{name:"Open result in Playground"})).toHaveAttribute(
    "href", "/cabinet?section=playground&generation_id="+gen.id+"&lang=en",
  );
  await expect(page.getByText(gen.prompt,{exact:true})).toBeVisible();
});

test("English Playground history result preserves GET identity and shows neutral read error", async ({page}) => {
  const id = "7bbfc891-3a4f-4ef7-a6c3-51a7b0df13fc";
  await page.route("**/cabinet/workspace-data*", route => route.fulfill({json:{
    section:"playground",docsUrl:"/docs",balanceDisplay:"420.75 ₽",scope:"synthetic",
    csrf:"test-csrf",modelId:"",generationId:id,
  }}));
  await page.route("**/cabinet/playground/catalog", route => route.fulfill({json:{models:[],keys:[]}}));
  await page.route("**/cabinet/playground/results/*", route => {
    expect(route.request().method()).toBe("GET");
    expect(new URL(route.request().url()).pathname).toBe("/cabinet/playground/results/"+id);
    return route.fulfill({status:404,json:{detail:"synthetic_not_found"}});
  });
  await page.goto("/cabinet-ui/?section=playground&generation_id="+id+"&lang=en");
  await expect(page.getByRole("heading",{name:"Result",exact:true})).toBeVisible();
  await expect(page.getByText("Result unavailable. Check request history.",{exact:true})).toBeVisible();
  await expect(page.getByText("synthetic_not_found")).toHaveCount(0);
  await expect(page.getByRole("link",{name:"Request history"})).toHaveAttribute("href","/cabinet-ui/?section=logs&lang=en");
});

for (const rejected of [false,true]) test("English Playground preserves the exact paid request (rejected=" + rejected + ")",async({page})=>{
  await page.setViewportSize({width:390,height:844});
  const model={id:"test-image",name:"Test image",category:"image",protocols:["images/generations","images/edits"],
    default_protocol:"images/generations",controls:{n:{max:1},references:{images:1}}};
  await page.route("**/cabinet/workspace-data*",route=>route.fulfill({json:{section:"playground",docsUrl:"/docs",
    balanceDisplay:"420.75 ₽",csrf:"test-csrf",scope:"test-composer-en",modelId:"",generationId:""}}));
  await page.route("**/cabinet/playground/catalog",route=>route.fulfill({json:{models:[model],keys:[{id:"test-key",name:"Backend"}]}}));
  let quote:Record<string,unknown>|null=null,runs=0;
  await page.route("**/cabinet/playground/quote",route=>{
    expect(route.request().method()).toBe("POST");
    expect(route.request().headers()["x-csrf-token"]).toBe("test-csrf");
    quote=route.request().postDataJSON();
    expect(quote).toEqual({protocol:"images/generations",api_key_id:"test-key",idempotency_key:expect.any(String),
      body:{model:"test-image",prompt:"Synthetic prompt",n:1}});
    return route.fulfill({json:{estimate_rub:"2.42",quote_token:"test-quote",expires_at:Math.floor(Date.now()/1000)+300,notice:"Оценка"}});
  });
  await page.route("**/cabinet/playground/run",route=>{
    runs++;
    expect(route.request().method()).toBe("POST");
    expect(route.request().headers()["x-csrf-token"]).toBe("test-csrf");
    expect(route.request().postDataJSON()).toEqual({...quote,quote_token:"test-quote"});
    return rejected ? route.fulfill({status:402,json:{detail:"synthetic private detail"}})
      : route.fulfill({json:{id:"synthetic-result",data:[]}});
  });
  await page.route("**/cabinet/playground/results/*",route=>route.fulfill({json:{status:"completed",charge_rub:"2.42",response:{data:[]}}}));
  await page.goto("/cabinet-ui/?section=playground&lang=en");
  const calculate=page.getByRole("button",{name:"Calculate estimate"}),submit=page.getByRole("button",{name:"Send paid request"});
  await expect(submit).toBeDisabled();
  await calculate.click();
  await expect(page.getByText("Enter a prompt before continuing.")).toBeVisible();
  expect(quote).toBeNull();
  await page.getByLabel("HTTPS URL").fill("http://example.test/input.png");
  await page.getByRole("button",{name:"Add URL",exact:true}).click();
  await expect(page.getByText("Enter a valid HTTPS URL for the file.")).toBeVisible();
  await page.getByLabel("HTTPS URL").clear();
  await page.getByLabel("Prompt",{exact:true}).fill("Synthetic prompt");
  await calculate.click();
  await expect(page.getByText(/Estimate: 2\.42 ₽\./)).toBeVisible();
  await expect(submit).toBeEnabled();
  expect(runs).toBe(0);
  await submit.click();
  if (rejected) {
    await expect(page.getByText(/Not enough available balance/)).toBeVisible();
    await expect(page.getByText("synthetic private detail")).toHaveCount(0);
    await expect(submit).toBeDisabled();
  } else await expect(page.getByText(/Completed · synthetic-result · Charged 2\.42 ₽/)).toBeVisible();
  expect(runs).toBe(1);
});

test("English overview and analytics keep UTC dates, exact rubles and period navigation", async ({page})=>{
  const today=new Date().toISOString().slice(0,10);
  const recent=[{id:"sample-request",model:"model-id",status:"completed",amount:"18.50",createdAt:"2026-03-08T10:12:00"}];
  await page.route("**/cabinet/workspace-data*",route=>{
    const params=new URL(route.request().url()).searchParams;
    expect(params.get("lang")).toBe("en");
    const section=params.get("section"),days=Number(params.get("days")??30), hasData=days!==7;
    const usage={days,requests:hasData?1234:0,completed:hasData?1:0,failed:0,spent:hasData?"18.50":"0.00",
      daily:hasData?[{date:today,requests:1234,spent:"18.50"}]:[],models:hasData?[{model:"model-id",requests:1234,spent:"18.50"}]:[]};
    return route.fulfill({json:{section,docsUrl:"/docs",balanceDisplay:"420.75 ₽",availableBalance:"420.75 ₽",
      activeKeys:0,keys:[],recent,usage}});
  });
  await page.goto("/cabinet-ui/?section=overview&lang=en");
  await expect(page.getByRole("heading",{name:"API overview"})).toBeVisible();
  await expect(page.getByText("8 Mar 2026, 10:12",{exact:true})).toBeVisible();
  await expect(page.getByText("1,234",{exact:true}).first()).toBeVisible();
  await expect(page.getByText("18,50 ₽",{exact:true}).first()).toBeVisible();
  await expect(page.getByText("No API keys yet.")).toBeVisible();
  await page.locator('a[href="/cabinet-ui/?section=activity&lang=en"]').first().click();
  await expect(page.getByRole("heading",{name:"Usage by model"})).toBeVisible();
  await expect(page.getByRole("img",{name:"Actual charges by day"})).toBeVisible();
  await expect(page.getByRole("link",{name:"30 days",exact:true})).toHaveAttribute("aria-current","page");
  await page.getByRole("link",{name:"7 days",exact:true}).click();
  await expect(page).toHaveURL(/section=activity&days=7&lang=en/);
  await expect(page.getByRole("link",{name:"7 days",exact:true})).toHaveAttribute("aria-current","page");
  await expect(page.getByText("No data for this period.")).toBeVisible();
});

test("mobile Quick Start shows safe next steps without submitting a request", async ({page}) => {
  await page.setViewportSize({width: 390, height: 844});
  await page.route("**/cabinet/integration-data*", route => route.fulfill({
    json: {...data, quickStart: {hasActiveKey: false, availableBalance: "0.00 ₽", hasAvailableBalance: false}},
  }));
  const writes: string[] = [];
  page.on("request", request => { if (request.method() === "POST") writes.push(request.url()); });
  await page.goto("/cabinet-ui/?model=" + id + "&lang=en");
  const quickStart = page.getByRole("region", {name: "Quick Start"});
  await expect(quickStart).toBeVisible();
  await expect(quickStart).toContainText("No active API key");
  await expect(quickStart.getByRole("link", {name: "Open key settings"})).toHaveAttribute(
    "href", "/cabinet-ui/?section=keys&lang=en");
  await expect(quickStart.getByRole("link", {name: "Open balance settings"})).toHaveAttribute(
    "href", "/cabinet-ui/?section=credits&lang=en");
  await quickStart.getByRole("link", {name: "View request example"}).click();
  await expect(page).toHaveURL(/#model-request-examples$/);
  await expect(page.locator("#model-request-examples")).toContainText("POST /v1/images/generations");
  expect(writes).toEqual([]);
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(390);
});

test("English referral rewards preserve the selected filter", async ({page})=>{
  await page.route("**/cabinet/workspace-data*",route=>{
    const type=new URL(route.request().url()).searchParams.get("type")||"";
    return route.fulfill({json:{section:"referrals",type,code:"refcode",link:"https://t.me/demo?start=ref_refcode",
      invited:1,earned:"10 ₽",topupRate:"7%",developmentRate:"20%",rows:[],page:1,pageSize:25,total:0,
      totals:{api_topup:{events:1,base:"100.00",amount:"7.00"}}}});
  });
  await page.goto("/cabinet-ui/?section=referrals&lang=en");
  await page.getByText("Referral message").click();
  await expect(page.getByText(/My referral link/)).toBeVisible();
  await page.getByRole("link",{name:/API deposits/}).click();
  await expect(page).toHaveURL(/type=api_topup/);
  await expect(page.getByText("No rewards in this category.")).toBeVisible();
});

test("Muse Image 2 custom size replaces presets and preserves output format",async({page})=>{
  const model={id:"muse-image-2",name:"Muse Image 2",category:"image",protocols:["images/generations","images/edits"],default_protocol:"images/generations",controls:{n:{max:4},frame:"aspect_ratio",resolutions:["1k","2k"],default_resolution:"1k",aspect_ratios:["1:1","16:9"],default_aspect_ratio:"1:1",response_formats:["b64_json","url"],output_formats:["png","jpeg"],custom_size:{min_pixels:262144,max_pixels:4608000,max_aspect_ratio:4},references:{images:10}}};
  await page.route("**/cabinet/workspace-data*",route=>route.fulfill({json:{section:"playground",docsUrl:"/docs",balanceDisplay:"420.75 ₽",csrf:"test-csrf",scope:"partner",modelId:"",generationId:""}}));
  await page.route("**/cabinet/playground/catalog",route=>route.fulfill({json:{models:[model],keys:[{id:"key",name:"Backend"}]}}));
  const requests:Record<string,unknown>[]=[];
  await page.route("**/cabinet/playground/quote",route=>{
    requests.push(route.request().postDataJSON().body);
    return route.fulfill({json:{estimate_rub:"1.50",quote_token:"signed",expires_at:Math.floor(Date.now()/1000)+300,notice:"Оценка"}});
  });
  await page.goto("/cabinet-ui/?section=playground");
  const quote=page.getByRole("button",{name:"Рассчитать стоимость"});
  await page.getByLabel("Задание").fill("Cup");
  await page.getByLabel("Формат файла").selectOption("jpeg");
  await page.getByLabel("Свой размер (ШxВ, заменяет пресеты)").fill("2688x1520");
  await quote.click();
  await expect(page.getByRole("button",{name:"Отправить платный запрос"})).toBeEnabled();
  expect(requests[0]).toMatchObject({model:"muse-image-2",size:"2688x1520",output_format:"jpeg",n:1});
  expect(requests[0]).not.toHaveProperty("resolution");
  expect(requests[0]).not.toHaveProperty("aspect_ratio");
  await page.getByLabel("Свой размер (ШxВ, заменяет пресеты)").fill("");
  await page.getByLabel("Разрешение").selectOption("2k");
  await quote.click();
  await expect(page.getByRole("button",{name:"Отправить платный запрос"})).toBeEnabled();
  expect(requests[1]).toMatchObject({resolution:"2k",aspect_ratio:"1:1",output_format:"jpeg"});
  expect(requests[1]).not.toHaveProperty("size");
});
