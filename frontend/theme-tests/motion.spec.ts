import { test, expect, type Page } from "@playwright/test";

test.use({ reducedMotion: "no-preference", viewport: { width: 1440, height: 900 } });

async function openHome(page: Page, blocked: string[] = []) {
  const origin = process.env.MOTION_LIVE_ORIGIN || "http://127.0.0.1:4174";
  await page.unrouteAll({behavior:"wait"});
  await page.route("**/*", route => {
    const url = new URL(route.request().url());
    if (url.origin === origin && !blocked.includes(url.pathname)) return route.continue();
    return route.abort();
  });
  const response = await page.goto(process.env.MOTION_LIVE_ORIGIN ? "/" : "/home.html");
  expect(response?.status()).toBe(200);
}
async function scrollScene(page: Page, progress: number) {
  await page.evaluate(progress => {
    const section = document.querySelector<HTMLElement>(".motion-scroll")!;
    const stage = document.querySelector<HTMLElement>(".motion-stage")!;
    const top = parseFloat(getComputedStyle(stage).top) || 0;
    const start = scrollY + section.getBoundingClientRect().top - top;
    scrollTo(0, start + progress * (section.offsetHeight - stage.offsetHeight));
  }, progress);
}
const currentTime = (page: Page) => page.locator("#motion-transform").evaluate(el => (el as HTMLVideoElement).currentTime);

test("real intro plays; transform is scrubbed in both directions; motion can be paused", async ({ page }) => {
  await openHome(page);
  await expect(page.locator("html")).toHaveClass(/motion-enabled/);
  const hero = page.locator("#motion-hero");
  await expect.poll(() => hero.evaluate(el => (el as HTMLVideoElement).currentTime), { timeout: 15000 }).toBeGreaterThan(.1);
  await expect(hero).toHaveJSProperty("muted", true);
  await expect(hero).toHaveCSS("opacity", "1");
  const heroBounds = (await hero.boundingBox())!;
  expect(heroBounds.width).toBeGreaterThan(1400);
  await page.mouse.move(heroBounds.x + heroBounds.width * .79, heroBounds.y + heroBounds.height * .45);
  await expect.poll(() => page.locator(".motion-pixel-field").evaluate(el => {
    const canvas = el as HTMLCanvasElement;
    const ctx = canvas.getContext("2d");
    return Boolean(ctx && ctx.getImageData(0, 0, canvas.width, canvas.height).data.some((v, i) => i % 4 === 3 && v > 0));
  })).toBe(true);
  await page.mouse.move(0, 0);
  const height = await page.locator(".motion-scroll").evaluate(el => (el as HTMLElement).offsetHeight);
  await page.locator("#motion-play").click();
  await expect(page.locator("#motion-play")).toHaveAttribute("aria-pressed", "false");
  await expect(hero).toHaveJSProperty("paused", true);
  expect(await page.locator(".motion-scroll").evaluate(el => (el as HTMLElement).offsetHeight)).toBe(height);
  await page.locator("#motion-play").click();
  await scrollScene(page, .25);
  await expect.poll(() => currentTime(page), { timeout: 15000 }).toBeGreaterThan(1.5);
  await scrollScene(page, .8);
  await expect.poll(() => currentTime(page), { timeout: 15000 }).toBeGreaterThan(6);
  await scrollScene(page, .15);
  await expect.poll(() => currentTime(page), { timeout: 15000 }).toBeLessThan(3);
  const stage = page.locator(".motion-stage");
  const box = await stage.boundingBox();
  expect(box).not.toBeNull();
  await page.mouse.move(box!.x + box!.width / 2, box!.y + box!.height / 2);
  await expect.poll(() => page.locator(".motion-halftone").evaluate(el => {
    const canvas = el as HTMLCanvasElement;
    const ctx = canvas.getContext("2d");
    if (!ctx || !canvas.width || !canvas.height) return false;
    const data = ctx.getImageData(0, 0, canvas.width, canvas.height).data;
    for (let i = 3; i < data.length; i += 4) if (data[i] > 0) return true;
    return false;
  })).toBe(true);
});

test("reduced motion is static and never requests the video files", async ({ page }) => {
  await page.emulateMedia({ reducedMotion: "reduce" });
  const requests: string[] = [];
  page.on("request", r => { if (r.url().endsWith(".mp4")) requests.push(r.url()); });
  await openHome(page);
  await expect(page.locator("#motion-play")).toBeVisible();
  await expect(page.locator("#motion-play")).toHaveAttribute("aria-pressed", "false");
  await expect(page.locator("#motion-hero")).not.toHaveAttribute("src", /.+/);
  await page.locator(".motion-chrome").scrollIntoViewIfNeeded();
  await expect(page.locator("#motion-chrome")).not.toHaveAttribute("src", /.+/);
  await expect(page.locator("#motion-transform")).not.toHaveAttribute("src", /.+/);
  expect(requests).toEqual([]);
  await expect(page.locator(".hero-actions").getByRole("link", { name: "Каталог моделей" })).toHaveAttribute("href", "/models");
});

test("mobile shows real visible hero video above the fold and can scrub the transformation", async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await openHome(page);
  await expect(page.locator("#motion-play")).toBeVisible();
  const hero = page.locator("#motion-hero");
  await expect.poll(() => hero.evaluate(el => (el as HTMLVideoElement).currentTime), { timeout: 15000 }).toBeGreaterThan(.1);
  await expect(hero).toHaveClass(/is-playing/);
  await expect(hero).toHaveCSS("opacity", "1");
  expect((await hero.boundingBox())!.y).toBeLessThan(600);
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(390);
  await scrollScene(page, .25);
  await expect.poll(() => currentTime(page), { timeout: 15000 }).toBeGreaterThan(1.5);
  await scrollScene(page, .8);
  await expect.poll(() => currentTime(page), { timeout: 15000 }).toBeGreaterThan(6);
  await scrollScene(page, .15);
  await expect.poll(() => currentTime(page), { timeout: 15000 }).toBeLessThan(3);
  const local = page.locator(".motion-stage [data-motion-toggle]");
  await expect(local).toBeVisible();
  await local.click();
  await expect(local).toHaveAttribute("aria-pressed", "false");
});

test("reduced motion is respected by default but users can explicitly play the intro", async ({ page }) => {
  await page.emulateMedia({ reducedMotion: "reduce" });
  await openHome(page);
  const hero = page.locator("#motion-hero");
  await expect(hero).not.toHaveAttribute("src", /.+/);
  const replay = page.locator("#motion-replay");
  await expect(replay).toBeVisible();
  await replay.click();
  await expect.poll(() => hero.evaluate(el => (el as HTMLVideoElement).currentTime), { timeout: 15000 }).toBeGreaterThan(.1);
  await expect(hero).toHaveCSS("opacity", "1");
  await expect(page.locator("#motion-play")).toHaveAttribute("aria-pressed", "false");
});

test("failed video keeps a usable poster, heading and catalog link", async ({ page }) => {
  await openHome(page, ["/ui/motion-hero.mp4", "/ui/motion-transform.mp4"]);
  await expect(page.locator("#motion-hero")).not.toHaveClass(/is-playing/);
  await expect(page.locator(".motion-mobile-art img")).toBeVisible();
  await page.locator(".motion-scroll").scrollIntoViewIfNeeded();
  await expect(page.locator(".motion-scroll")).toHaveClass(/is-fallback/, { timeout: 15000 });
  await expect(page.locator(".motion-stage-copy h2")).toBeVisible();
  await expect(page.locator(".motion-stage-copy a")).toHaveAttribute("href", "#possibilities");
});

test("record rendered desktop and mobile scenes for visual review", async ({ page }, testInfo) => {
  for (const [label, width, height] of [["desktop",1440,900], ["mobile",390,844]] as const) {
    await page.setViewportSize({width,height});
    await openHome(page);
    const hero = page.locator("#motion-hero");
    await expect.poll(() => hero.evaluate(el => (el as HTMLVideoElement).currentTime), {timeout:15000}).toBeGreaterThan(.1);
    await page.evaluate(async () => { await document.fonts.ready; });
    await page.screenshot({path:testInfo.outputPath(label+"-hero.png")});
    await scrollScene(page,.55);
    await expect.poll(() => currentTime(page), {timeout:15000}).toBeGreaterThan(4);
    await page.screenshot({path:testInfo.outputPath(label+"-transform.png")});
    await page.locator("#capabilities-title").scrollIntoViewIfNeeded();
    await page.screenshot({path:testInfo.outputPath(label+"-gallery.png")});
  }
});
