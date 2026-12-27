// Run this against a local Studio with Playwright installed for testing.
const assert = require("node:assert/strict");
const { chromium, firefox, webkit } = require("playwright");

async function main() {
  const root = new URL(process.argv[2]);
  assert.equal(root.protocol, "http:");
  assert.equal(root.hostname, "127.0.0.1");
  const engine = process.env.STUDIO_BROWSER || "chromium";
  const type = { chromium, firefox, webkit }[engine];
  assert.ok([chromium, firefox, webkit].includes(type), "Unsupported STUDIO_BROWSER");
  const browser = await type.launch(type === chromium ? { executablePath: process.env.CHROMIUM_PATH } : {});
  try {
    const page = await browser.newPage();
    page.setDefaultTimeout(60000);
    const errors = [];
    page.on("pageerror", error => errors.push(error.message));
    await page.route("**/*", route =>
      new URL(route.request().url()).origin === root.origin ? route.continue() : route.abort());
    await page.goto(root.href, { waitUntil: "domcontentloaded" });
    await page.waitForFunction(() => [...document.images].some(i => i.complete && i.naturalWidth > 0));
    for (const width of [1280, 900, 800, 768, 420, 390, 360, 320]) {
      await page.setViewportSize({ width, height: 760 });
      await page.waitForFunction(w => innerWidth === w, width);
      await page.evaluate(() => new Promise(resolve =>
        requestAnimationFrame(() => requestAnimationFrame(resolve))));
      const view = await page.evaluate(() => {
        const fields = [...document.querySelectorAll("input:not([type=hidden]),textarea,select")];
        const missing = fields.filter(el => {
          const named = [...el.labels].some(label =>
            label.control === el && label.textContent.trim() !== "");
          return !named && !el.getAttribute("aria-label")?.trim();
        });
        const controls = [...fields, ...document.querySelectorAll("button, a[href]")];
        const outside = controls.filter(el => {
          const r = el.getBoundingClientRect();
          return r.width > 0 && (r.left < -2 || r.right > innerWidth + 2);
        });
        return {
          pageWidth: document.documentElement.scrollWidth,
          preview: Math.max(...[...document.images].map(i => i.clientWidth)),
          count: fields.length,
          unlabeled: missing.map(el => el.id),
          outside: outside.map(el => el.id || el.textContent.trim()),
        };
      });
      assert.ok(view.count > 0);
      assert.deepEqual(view.unlabeled, [], "Fields need an accessible name");
      assert.deepEqual(view.outside, [], "Controls must fit at " + width + " px");
      assert.equal(view.pageWidth, width);
      assert.ok(view.preview >= Math.min(200, width * 0.6), JSON.stringify(view));
      if (width <= 800) {
        assert.ok(view.preview >= width - 30, JSON.stringify(view));
        const navigation = page.getByRole("navigation");
        await navigation.getByText("Preview", { exact: true }).click();
        await page.waitForFunction(() => {
          const image = document.getElementById("preview").getBoundingClientRect();
          return image.y >= 45 && image.y < innerHeight;
        });
        await navigation.getByText("Settings", { exact: true }).click();
        await page.waitForFunction(() => {
          const box = document.getElementById("settings").getBoundingClientRect();
          return box.top >= 45 && box.top < innerHeight;
        });
      }
    }
    const source = page.locator("#src");
    const ready = () => page.waitForFunction(() =>
      document.getElementById("png").hasAttribute("href") &&
      document.getElementById("json").hasAttribute("href"));
    await ready();
    await source.fill("");
    assert.equal(await page.locator("#png").getAttribute("href"), null);
    assert.equal(await page.locator("#json").getAttribute("href"), null);
    await page.locator("#assemble").click();
    await page.getByText("Enter a program before assembling.").waitFor();
    assert.ok(await page.locator("#play").isDisabled());
    // Return the first result after the second run has finished.
    let release, signal;
    const stalled = new Promise(resolve => { release = resolve; });
    const arrived = new Promise(resolve => { signal = resolve; });
    await page.route("**/api/summary?**", async route => {
      const response = await route.fetch();
      signal();
      await stalled;
      await route.fulfill({response});
    }, {times: 1});
    await source.fill("LDI R0, 3\nHLT");
    await page.locator("#assemble").click();
    await arrived;
    await source.fill("LDI R0, 9\nHLT");
    await page.locator("#assemble").click();
    await ready();
    const old = page.waitForResponse(response =>
      response.url().includes("/api/summary?") &&
      new URL(response.url()).searchParams.get("source") === "LDI R0, 3\nHLT");
    release();
    await (await old).finished();
    await page.evaluate(() => new Promise(r => requestAnimationFrame(() => requestAnimationFrame(r))));
    const link = await page.locator("#json").evaluate(el => el.href);
    assert.equal(new URL(link).searchParams.get("source"), "LDI R0, 9\nHLT");
    const trace = await page.request.get(link);
    assert.equal((await trace.json()).registers.R0, 9);
    await page.locator("#cycle").press("End");
    await page.waitForFunction(() => document.getElementById("stats").textContent.includes("R0=09"));
    await ready();
    assert.equal(new URL(await page.locator("#png").evaluate(el => el.href)).searchParams.get("cycle"),
      await page.locator("#cycle").inputValue());
    assert.deepEqual(errors, []);
    console.log("Studio passed at eight widths");
  } finally {
    await browser.close();
  }
}
main().catch(error => { console.error(error); process.exitCode = 1; });
