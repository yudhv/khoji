// Real local audio and manifests; this read-only comparison must never POST labels.
const { chromium } = require("playwright");
const assert = require("node:assert/strict");
const fs = require("node:fs/promises");
const crypto = require("node:crypto");
const path = require("node:path");
const origin = process.env.KHOJI_URL || "http://127.0.0.1:8766";
const run = "cached_pilot_20261012";
const base = `${origin}/repair-explorer-prototype.html?run_id=${run}`;
const runPath = path.join("data/phase1/label_repairs", run);
async function hashes() {
  const result = {};
  for (const name of (await fs.readdir(runPath)).filter((n) => /\.jsonl?$/.test(n))) {
    result[name] = crypto.createHash("sha256").update(await fs.readFile(path.join(runPath, name))).digest("hex");
  }
  return result;
}

(async () => {
  const before = await hashes();
  const browser = await chromium.launch({ channel: "chrome", headless: true });
  const results = [];
  let lastPage;
  try {
    for (const [name, viewport] of [["desktop", { width: 1440, height: 1000 }], ["mobile", { width: 390, height: 844 }]]) {
      const page = await browser.newPage({ viewport });
      lastPage = page;
      const errors = [], writes = [];
      page.on("pageerror", (e) => errors.push(e.message));
      page.on("request", (r) => { if (!["GET", "HEAD"].includes(r.method())) writes.push(r.url()); });
      const data = await (await page.request.get(`${origin}/api/repair-review-state?run_id=${run}`)).json();
      // User corrections legitimately change coverage; derive the oracle from
      // persisted API evidence, not the browser implementation or a stale count.
      const coverageIds = new Set();
      for (const w of data.windows) {
        const labels = new Map(w.segments.map((s) => [s.segment_id,
          ["proposed_line", "text_equivalent_ids"].includes(s.status) ? s.candidate_line_ids : []]));
        for (const [id, event] of Object.entries(data.corrections?.[w.window_id] || {})) {
          if (event.after?.provenance === "machine_proposal") continue;
          labels.set(id, event.after?.assignment === "line" ? event.after.candidates.map((c) => c.line_id) : []);
        }
        for (const ids of labels.values()) for (const id of ids) coverageIds.add(id);
      }
      const sample = data.windows.find((w) => !data.corrections?.[w.window_id] && w.status === "has_proposals" && w.segments.some((s) => s.relative_start_seconds > 0));
      const initial = `${base}&window_id=${encodeURIComponent(sample.window_id)}`;
      await page.goto(initial);
      await page.waitForFunction(() => document.querySelectorAll(".queue-row").length === 60 && document.getElementById("audio").readyState >= 1);
      assert.equal(await page.locator("audio").count(), 1);
      const source = await page.locator("audio").getAttribute("src");
      const initialTime = await page.locator("audio").evaluate((a) => a.currentTime);
      await page.locator("audio").evaluate((a) => a.play());
      await page.waitForFunction((t) => document.getElementById("audio").currentTime > t + .3, initialTime);
      for (const view of ["timeline", "coverage", "similarity"]) {
        const t = await page.locator("audio").evaluate((a) => a.currentTime);
        await page.locator(`[data-view=${view}]`).click();
        await page.waitForTimeout(200);
        assert.equal(await page.locator("audio").getAttribute("src"), source);
        assert.ok(await page.locator("audio").evaluate((a, t) => !a.paused && a.currentTime >= t, t));
        assert.ok(new URL(page.url()).searchParams.get("variant") === view);
        assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth));
      }
      await page.locator("audio").evaluate((a) => a.pause());
      for (const view of ["timeline", "coverage", "similarity"]) {
        await page.locator(`[data-view=${view}]`).click();
        await page.waitForTimeout(200);
        if (view === "timeline") assert.equal(await page.locator("#timelinePlot .point").count(), 60);
        if (view === "coverage") assert.equal(await page.locator(".canonical-row").count(), coverageIds.size);
        if (view === "similarity") assert.equal(await page.locator("#similarityPlot .point").count(), 60);
        await page.screenshot({ path: `.tmp/explorer-${view}-${name}.png`, fullPage: true });
      }
      const waveform = await page.locator("#waveform").evaluate((c) => {
        const p = c.getContext("2d").getImageData(0, 0, c.width, c.height).data;
        let nonblank = 0; for (let i = 3; i < p.length; i += 4) if (p[i] > 0) nonblank++;
        return nonblank;
      });
      assert.ok(waveform > 1000);

      // A manually chosen source with several line identities tests playback-driven text.
      const progression = data.windows.find((w) => !data.corrections?.[w.window_id] && new Set(w.segments.filter((s) => s.status === "proposed_line").flatMap((s) => s.candidate_line_ids)).size > 1);
      assert.ok(progression);
      await page.goto(`${base}&variant=timeline&window_id=${encodeURIComponent(progression.window_id)}`);
      await page.waitForFunction(() => document.getElementById("audio").readyState >= 1);
      for (const s of progression.segments.filter((s) => s.status === "proposed_line")) {
        const t = (s.relative_start_seconds + s.relative_end_seconds) / 2;
        await page.locator("audio").evaluate((a, t) => { a.currentTime = t; }, t);
        await page.waitForFunction((ids) => [...document.querySelectorAll(".shabad-line.active")].some((p) => ids.includes(p.dataset.lineId)), s.candidate_line_ids);
      }
      if (progression.segments.every((s) => s.relative_start_seconds > .1)) {
        await page.locator("audio").evaluate((a) => { a.currentTime = 0; });
        await page.waitForFunction(() => document.querySelectorAll(".shabad-line.active").length === 0);
      }

      await page.locator("[data-view=coverage]").click();
      await page.locator(".canonical-row").first().click();
      await page.waitForFunction(() => document.getElementById("queueTitle").textContent.includes("renditions"));
      assert.ok(await page.locator(".queue-row").count() >= 2);
      await page.locator("audio").evaluate((a) => a.pause());
      await page.locator("#loop").check();
      const timeBeforeLoop = await page.locator("audio").evaluate((a) => a.currentTime);
      await page.locator("audio").evaluate((a) => { a.currentTime = a.duration - .05; });
      await page.waitForFunction((t) => document.getElementById("audio").currentTime < t + .2, timeBeforeLoop);
      await page.locator("#autoAdvance").check();
      assert.equal(await page.locator("#loop").isChecked(), false);
      const currentSource = await page.locator("audio").getAttribute("src");
      await page.locator("audio").evaluate((a) => { a.currentTime = a.duration - .3; return a.play(); });
      await page.waitForFunction((src) => document.getElementById("audio").getAttribute("src") !== src, currentSource);
      await page.locator("audio").evaluate((a) => a.pause());
      await page.locator("#autoAdvance").uncheck();
      await page.locator("#clearSelection").click();

      await page.locator("[data-view=similarity]").click();
      await page.waitForFunction(() => document.getElementById("visualization").getAttribute("aria-busy") === "false");
      const point = page.locator("#similarityPlot .point").first();
      const pointBox = await point.boundingBox();
      const footerBox = await page.locator(".transport").boundingBox();
      if (pointBox.y + pointBox.height > footerBox.y) await page.evaluate((delta) => window.scrollBy(0, delta), pointBox.y + pointBox.height - footerBox.y + 50);
      await point.click({ force: true });
      await page.waitForFunction(() => document.getElementById("queueTitle").textContent === "Acoustic neighbors");
      assert.equal(await page.locator(".queue-row").count(), 6);
      await page.locator("audio").evaluate((a) => a.pause());
      await page.locator("#clearSelection").click();
      if (name === "desktop") {
        await page.locator("#similarityPlot").scrollIntoViewIfNeeded();
        const box = await page.locator("#similarityPlot .nsewdrag").boundingBox();
        await page.mouse.move(box.x + 12, box.y + 12);
        await page.mouse.down(); await page.mouse.move(box.x + box.width * .65, box.y + box.height * .75, { steps: 16 }); await page.mouse.up();
        await page.waitForFunction(() => document.getElementById("queueTitle").textContent === "Map selection");
        assert.ok(await page.locator(".queue-row").count() > 0);
        assert.ok(await page.locator(".queue-row").count() < 60);
      }
      await page.locator("#statusFilter").selectOption("reviewed");
      assert.equal(await page.locator(".queue-row").count(), 0);
      assert.equal(await page.locator("audio").getAttribute("src"), null);
      assert.equal(await page.locator("#replay").isDisabled(), true);
      await page.locator("#resetFilters").click();
      assert.equal(await page.locator(".queue-row").count(), 60);
      await page.locator("#search").fill("SGGS:H0AX");
      assert.ok(await page.locator(".queue-row").count() > 0);
      assert.ok(await page.locator(".queue-row").count() < 60);
      await page.locator("#resetFilters").click();
      await page.locator("#statusFilter").selectOption("quarantined");
      const auditLink = await page.locator("#auditClip").getAttribute("href");
      const expectedWindow = new URL(auditLink, origin).searchParams.get("window_id");
      await page.goto(origin + auditLink);
      await page.waitForFunction(() => document.getElementById("windowSelect").options.length === 60);
      assert.equal(await page.locator("#queueSelect").inputValue(), "all");
      assert.equal(new URL(page.url()).searchParams.get("window_id"), expectedWindow);
      assert.deepEqual(writes, []);
      assert.deepEqual(errors, []);
      results.push({ viewport: name, views: 3, real_audio: true, linked_selection: true, playback_follows_canonical: true, loop: true, auto_next: true, waveform_pixels: waveform, label_writes: 0, errors });
      await page.close();
    }
    const replay = "cached_joined_words_20261013", target = "7wlNZ3VCSWQ:3600.000-3630.000";
    for (const [name, viewport] of [["desktop", { width: 1440, height: 1000 }], ["mobile", { width: 390, height: 844 }]]) {
      const page = await browser.newPage({ viewport }); lastPage = page;
      const errors = [], writes = [];
      page.on("pageerror", (e) => errors.push(e.message));
      page.on("request", (r) => { if (!["GET", "HEAD"].includes(r.method())) writes.push(r.url()); });
      await page.goto(`${origin}/repair-explorer-prototype.html?${new URLSearchParams({run_id: replay, window_id: target})}`);
      await page.waitForFunction(() => document.getElementById("audio").readyState >= 1);
      assert.equal(await page.locator("#detailTimeline button[data-segment-id]").count(), 5);
      const quality = await page.locator("#detailMeta").textContent();
      assert.ok(Number(quality.match(/([\d.]+)s overlapping/)[1]) > 0, quality);
      for (const selector of ["#intervals", ".detail-track"]) {
        assert.ok(await page.locator(selector).evaluateAll((tracks) => tracks.every((track) => {
          const boxes = [...track.querySelectorAll("button")].map((b) => b.getBoundingClientRect());
          return boxes.every((a, i) => boxes.slice(i + 1).every((b) => a.right <= b.left + .1 || b.right <= a.left + .1 || a.bottom <= b.top || b.bottom <= a.top));
        })), "Overlapping evidence must occupy separate visual lanes");
      }
      await page.locator("audio").evaluate((a) => { a.currentTime = 1; return a.play(); });
      await page.waitForSelector('.shabad-line.active[data-line-id="SGGS:BSXZ"]');
      await page.locator("audio").evaluate((a) => { a.pause(); a.currentTime = 22; });
      await page.waitForSelector('.shabad-line.active[data-line-id="SGGS:NPTC"]');
      await page.screenshot({path: `.tmp/explorer-joined-${name}.png`, fullPage: true});
      assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth));
      assert.deepEqual(errors, []); assert.deepEqual(writes, []);
      console.log(`${name}: live joined-word replay, refrain/next-line playback, visible timing overlap, no writes passed`);
      await page.close();
    }
    assert.deepEqual(await hashes(), before);
    await fs.writeFile(".tmp/explorer-browser-checks.json", JSON.stringify({ results, source_manifests_unchanged: true }, null, 2) + "\n");
    console.log(JSON.stringify(results, null, 2));
  } catch (e) {
    if (lastPage && !lastPage.isClosed()) {
      await lastPage.screenshot({ path: ".tmp/explorer-failure.png", fullPage: true });
      console.error(await lastPage.evaluate(() => ({ url: location.href, queue: document.getElementById("queueTitle").textContent, error: document.getElementById("error").textContent, busy: document.getElementById("visualization").getAttribute("aria-busy") })));
    }
    throw e;
  } finally { await browser.close(); }
})().catch((e) => { console.error(e); process.exitCode = 1; });
