// Run against a local Khoji server. Writes no human audit to the real dataset.
const { chromium } = require("playwright");
const assert = require("node:assert/strict");
const fs = require("node:fs/promises");

(async () => {
  const browser = await chromium.launch({ headless: true, channel: process.env.KHOJI_BROWSER_CHANNEL || "chrome" });
  const origin = process.env.KHOJI_URL || "http://127.0.0.1:8766";
  const results = [];
  await fs.mkdir(".tmp", { recursive: true });
  try {
    for (const [name, viewport] of [["desktop", { width: 1440, height: 1000 }], ["mobile", { width: 390, height: 844 }]]) {
      const page = await browser.newPage({ viewport });
      const errors = [];
      page.on("pageerror", (error) => errors.push(error.message));
      await page.goto(origin + "/repair-review");
      await page.waitForFunction(() => document.getElementById("windowSelect").options.length > 0);
      assert.equal(await page.locator("#evidence").isVisible(), false);
      await page.waitForFunction(() => document.getElementById("audio").duration > 0);
      await page.locator("#reveal").click();
      assert.ok(await page.locator(".repair-segment").count() > 0);
      assert.equal(await page.locator("#accept").isDisabled(), true);
      await page.locator(".repair-segment").first().click();
      const before = await page.locator("#audio").evaluate((a) => a.currentTime);
      await page.locator("#audio").evaluate((a) => a.play());
      await page.waitForFunction((t) => document.getElementById("audio").currentTime > t + .25, before);
      await page.locator("#audio").evaluate((a) => a.pause());
      assert.equal(await page.locator("#audio").evaluate((a) => a.error), null);
      assert.ok(await page.locator(".repair-line.active").count() > 0);
      await page.screenshot({ path: `.tmp/repair-review-${name}.png`, fullPage: true });
      assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth));

      let posted;
      await page.route("**/api/repair-review", async (route) => {
        posted = route.request().postDataJSON();
        await route.fulfill({ json: { ok: true, review: { ...posted, reviewer_type: "browser_test_not_human" } } });
      });
      await page.locator("#listened").check();
      await page.locator("#audioKind").selectOption("kirtan");
      await page.locator("#accept").click();
      await page.waitForFunction(() => document.getElementById("saveStatus").textContent.startsWith("Saved:"));
      assert.equal(posted.decision, "line_correct");
      assert.equal(posted.timing, "not_checked");
      assert.equal(posted.audio_kind, "kirtan");
      assert.ok(posted.segment_id && posted.repair_windows_sha256);
      await page.locator("#nextInterval").click();
      assert.ok(await page.locator("#audio").evaluate((a) => a.currentTime) > before);
      assert.equal(await page.locator("#listened").isChecked(), false);
      await page.locator("#next").click();
      assert.equal(await page.locator("#evidence").isVisible(), false);
      await page.waitForFunction(() => document.getElementById("audio").readyState >= 1);
      assert.equal(await page.locator("#audio").evaluate((a) => a.paused), true);
      await page.locator("#queueSelect").selectOption("excluded");
      await page.locator("#reveal").click();
      assert.equal(await page.locator("#accept").textContent(), "Exclusion correct");
      await page.locator("#queueSelect").selectOption("all");
      const count = await page.locator("#windowSelect option").count();
      assert.equal(count, 60);
      assert.deepEqual(errors, []);
      results.push({ viewport: name, windows: count, audio_playback: true, no_horizontal_overflow: true,
                     save_request_mocked: true, browser_errors: errors });
      await page.close();
    }
    await fs.writeFile(".tmp/repair-review-browser-checks.json", JSON.stringify(results, null, 2) + "\n");
    console.log(JSON.stringify(results, null, 2));
  } finally { await browser.close(); }
})().catch((error) => { console.error(error); process.exitCode = 1; });
