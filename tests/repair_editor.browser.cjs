// Real HTTP saves target only a disposable fixture; source audio is never changed.
const { chromium } = require("playwright");
const { spawn } = require("node:child_process");
const { createInterface } = require("node:readline");
const { once } = require("node:events");
const fs = require("node:fs/promises");
const path = require("node:path");
const crypto = require("node:crypto");
const assert = require("node:assert/strict");

async function sourceHashes() {
  const root = "data/phase1/label_repairs/cached_pilot_20261012", result = {};
  for (const file of (await fs.readdir(root)).filter((f) => /\.jsonl?$/.test(f))) result[file] = crypto.createHash("sha256").update(await fs.readFile(path.join(root, file))).digest("hex");
  return result;
}
(async () => {
  const original = await sourceHashes();
  const server = spawn(".venv/bin/python", ["-u", "tests/serve_repair_editor_fixture.py"], { env: { ...process.env, PYTHONPATH: "src" }, stdio: ["ignore", "pipe", "inherit"] });
  const lines = createInterface({ input: server.stdout });
  let browser, page;
  try {
    const [line] = await Promise.race([once(lines, "line"), new Promise((_, reject) => setTimeout(() => reject(new Error("Fixture startup timed out")), 30000).unref())]);
    const info = JSON.parse(line);
    const api = `${info.origin}/api/repair-review-state?run_id=${info.run_id}`;
    const url = `${info.origin}/repair-explorer-prototype.html?${new URLSearchParams(info)}`;
    browser = await chromium.launch({ channel: "chrome", headless: true });
    for (const [name, viewport] of [["desktop", { width: 1440, height: 1000 }], ["mobile", { width: 390, height: 844 }]]) {
      page = await browser.newPage({ viewport });
      const errors = []; page.on("pageerror", (e) => errors.push(e.message));
      await page.goto(url);
      await page.waitForFunction(() => document.getElementById("audio").readyState >= 1);
      const state = await (await page.request.get(api)).json();
      const window = state.windows.find((w) => w.window_id === info.window_id), segment = window.segments[0];
      const oldId = segment.candidate_line_ids[0];
      const beforeHistory = state.correction_history.filter((e) => e.window_id === info.window_id).length;
      const source = await page.locator("audio").getAttribute("src");
      const time = (segment.relative_start_seconds + segment.relative_end_seconds) / 2;
      await page.locator("audio").evaluate((a, time) => { a.currentTime = time; }, time);
      await page.locator("#editLabel").click();
      await page.waitForSelector("#editShabad .line-option");
      assert.equal(await page.locator("audio").count(), 1);
      await page.locator("#editReplay").click();
      await page.waitForFunction(() => !document.getElementById("audio").paused);
      await page.locator("#editPlay").click();
      await page.locator("#editSeek").evaluate((s, time) => { s.value = time; s.dispatchEvent(new Event("input", { bubbles: true })); }, time);
      await page.locator("#setStart").click();
      await page.locator("#editSeek").evaluate((s, time) => { s.value = time + 1; s.dispatchEvent(new Event("input", { bubbles: true })); }, time);
      await page.locator("#setEnd").click();
      const newStart = Number(await page.locator("#editStart").inputValue());
      const newEnd = Number(await page.locator("#editEnd").inputValue());
      assert.ok(Math.abs(newEnd - newStart - 1) < .02);
      // Corpus search then full-shabad selection, without changing recording or player.
      await page.locator("#editSearch").fill("krbkj");
      await page.waitForSelector('#editResults [data-line-id="SGGS:Q7PD"]');
      await page.locator('#editResults [data-line-id="SGGS:Q7PD"]').click();
      await page.waitForFunction(() => document.getElementById("editShabadId").textContent === "SGGS:DSB");
      assert.ok(await page.locator("#editShabad .line-option").count() > 2);
      const adjacent = page.locator('#editShabad .line-option:not([data-line-id="SGGS:Q7PD"])').last();
      const newId = await adjacent.getAttribute("data-line-id");
      await adjacent.click();
      await page.locator("#editListened").check(); await page.locator("#editTiming").check();
      await page.locator("#editNegative").check(); await page.locator("#editKind").selectOption("kirtan");
      await page.locator("#editNote").fill("Disposable browser test; not a genuine human annotation.");
      assert.equal(await page.locator("#editError").isVisible(), false);
      await page.screenshot({ path: `.tmp/editor-${name}.png`, fullPage: true });
      assert.ok(await page.locator("#labelEditor").evaluate((d) => d.scrollWidth <= d.clientWidth && d.getBoundingClientRect().right <= innerWidth));
      const savedResponse = page.waitForResponse((r) => r.url().endsWith("/api/repair-correction") && r.request().method() === "POST");
      await page.locator("#saveCorrection").click();
      const saved = await (await savedResponse).json(); assert.equal(saved.ok, true, JSON.stringify(saved));
      await page.waitForFunction(() => !document.getElementById("labelEditor").open && document.getElementById("selectionStatus").textContent === "Human edited");
      assert.equal(await page.locator("audio").getAttribute("src"), source);
      assert.ok(Math.abs(await page.locator("audio").evaluate((a) => a.currentTime) - newEnd) < .1);
      assert.equal(saved.correction.before.candidates[0].line_id, oldId);
      assert.equal(saved.correction.after.candidates[0].line_id, newId);
      assert.deepEqual(saved.correction.negative_line_ids, [oldId]);
      let examples = await (await page.request.get(`${info.origin}/api/repair-correction-examples?run_id=${info.run_id}`)).json();
      assert.equal(examples.examples.length, 1); assert.equal(examples.examples[0].positive.line_id, newId);
      assert.equal(examples.examples[0].eligible_for_gold_eval, false);
      await page.reload(); await page.waitForFunction((count) => Number(document.getElementById("historyCount").textContent) === count, beforeHistory + 1);
      await page.locator("audio").evaluate((a, t) => { a.currentTime = t; }, (newStart + newEnd) / 2);
      await page.waitForSelector(`.shabad-line.active[data-line-id="${newId}"]`);
      await page.locator("[data-view=coverage]").click();
      assert.ok((await page.locator("#coverageTable").textContent()).includes(newId));
      await page.locator("#correctionHistory summary").click();
      await page.locator("#historyList button").first().click();
      await page.waitForFunction((count) => Number(document.getElementById("historyCount").textContent) === count, beforeHistory + 2);
      examples = await (await page.request.get(`${info.origin}/api/repair-correction-examples?run_id=${info.run_id}`)).json();
      assert.equal(examples.examples.length, 0);
      // Closing a draft is not a write; all views still use the same audio element.
      await page.locator("#addInterval").click(); await page.locator("#editAssignment").selectOption("uncertain");
      await page.locator("#cancelEditor").click();
      assert.equal((await (await page.request.get(api)).json()).correction_history.filter((e) => e.window_id === info.window_id).length, beforeHistory + 2);
      if (name === "desktop") {
        // Simulate a lost success response: retry must reuse the event ID, not append twice.
        await page.locator("#editLabel").click();
        await page.waitForSelector("#editShabad .line-option");
        await page.locator(`#editShabad .line-option:not([data-line-id="${oldId}"])`).last().click();
        await page.locator("#editListened").check();
        await page.route("**/api/repair-correction", async (route) => {
          const response = await route.fetch(); assert.equal(response.status(), 200);
          await route.fulfill({ status: 503, contentType: "application/json", body: JSON.stringify({ ok: false, error: "Simulated lost response. Retry." }) });
        }, { times: 1 });
        await page.locator("#saveCorrection").click();
        await page.waitForFunction(() => document.getElementById("editError").textContent.includes("Simulated lost"));
        await page.locator("#saveCorrection").click();
        await page.waitForFunction(() => !document.getElementById("labelEditor").open);
        await page.waitForFunction((count) => Number(document.getElementById("historyCount").textContent) === count, beforeHistory + 3);
        await page.locator("#historyList button").first().click();
        await page.waitForFunction((count) => Number(document.getElementById("historyCount").textContent) === count, beforeHistory + 4);
        // Another tab writes while this draft is open. The UI must surface 409, not overwrite.
        await page.locator("#editLabel").click(); await page.waitForSelector("#editShabad .line-option");
        await page.locator("#editListened").check();
        const current = await (await page.request.get(api)).json();
        const previous = current.corrections[info.window_id][segment.segment_id];
        const remote = await page.request.post(`${info.origin}/api/repair-correction`, { data: {
          event_id: `remote_${crypto.randomUUID()}`, run_id: info.run_id, window_id: info.window_id,
          segment_id: segment.segment_id, expected_revision: previous.event_id, action: "correct",
          repair_windows_sha256: current.summary.repair_windows_sha256, assignment: "line", line_id: newId,
          start_seconds: segment.relative_start_seconds, end_seconds: segment.relative_end_seconds,
          listened: true, timing_verified: false, audio_kind: "not_checked", note: "Fixture concurrency test",
        } });
        assert.equal(remote.status(), 200);
        await page.locator("#saveCorrection").click();
        await page.waitForFunction(() => document.getElementById("editError").textContent.includes("edited elsewhere"));
        assert.equal((await (await page.request.get(api)).json()).correction_history.length, beforeHistory + 5);
        await page.locator("#cancelEditor").click(); await page.reload();
        await page.waitForFunction((count) => Number(document.getElementById("historyCount").textContent) === count, beforeHistory + 5);
        await page.locator("#correctionHistory summary").click(); await page.locator("#historyList button").first().click();
        await page.waitForFunction((count) => Number(document.getElementById("historyCount").textContent) === count, beforeHistory + 6);
        // A newly marked unknown interval is persisted, but never exported as a positive.
        await page.locator("#addInterval").click(); await page.locator("#editAssignment").selectOption("uncertain");
        await page.locator("#editStart").fill("0"); await page.locator("#editEnd").fill("1");
        await page.locator("#editListened").check(); await page.locator("#saveCorrection").click();
        await page.waitForFunction((count) => !document.getElementById("labelEditor").open && Number(document.getElementById("historyCount").textContent) === count, beforeHistory + 7);
        const added = await (await page.request.get(api)).json();
        assert.ok(added.correction_history.at(-1).segment_id.startsWith("manual:"));
        assert.equal((await (await page.request.get(`${info.origin}/api/repair-correction-examples?run_id=${info.run_id}`)).json()).examples.length, 0);
        await page.locator("#historyList button").first().click();
        await page.waitForFunction((count) => Number(document.getElementById("historyCount").textContent) === count, beforeHistory + 8);
      }
      assert.equal(await page.locator("audio").count(), 1);
      assert.deepEqual(errors, []);
      console.log(`${name}: search, full shabad, shared playback, timestamps, save, reload, coverage, export, undo, cancel, layout passed${name === "desktop" ? "; retry, conflict, new unknown interval passed" : ""}`);

      const target = "7wlNZ3VCSWQ:3600.000-3630.000";
      await page.goto(`${info.origin}/repair-explorer-prototype.html?${new URLSearchParams({run_id: info.run_id, window_id: target})}`);
      await page.waitForFunction(() => document.getElementById("audio").readyState >= 1);
      const initial = await (await page.request.get(api)).json();
      const originalSegments = initial.windows.find((w) => w.window_id === target).segments;
      const primaryId = originalSegments[0].segment_id;
      async function openFirst() {
        await page.locator("#editLabel").click();
        await page.locator("#editInterval").selectOption(primaryId);
        await page.waitForSelector('#editShabad [data-line-id="SGGS:BSXZ"]');
      }
      async function saveEdit() {
        await page.locator("#editListened").check();
        const response = page.waitForResponse((r) => r.url().endsWith("/api/repair-correction") && r.request().method() === "POST");
        await page.locator("#saveCorrection").click();
        const result = await (await response).json(); assert.equal(result.ok, true, JSON.stringify(result));
        await page.waitForFunction(() => !document.getElementById("labelEditor").open);
        await page.waitForFunction((id) => state.correction_history.at(-1)?.event_id === id, result.correction.event_id);
        return result.correction;
      }
      async function undoLatest() {
        await page.locator("#correctionHistory").evaluate((d) => { d.open = true; });
        const response = page.waitForResponse((r) => r.url().endsWith("/api/repair-correction") && r.request().method() === "POST");
        await page.locator("#historyList button").first().click();
        const result = await (await response).json(); assert.equal(result.ok, true);
        await page.waitForFunction((id) => state.correction_history.at(-1)?.event_id === id, result.correction.event_id);
      }
      await openFirst();
      await page.locator('#editShabad [data-line-id="SGGS:BSXZ"]').click();
      await page.locator("#wholeClip").click();
      await page.locator("#editSeek").evaluate((s) => { s.value = 19; s.dispatchEvent(new Event("input", {bubbles: true})); });
      await page.locator("#splitInterval").click();
      assert.ok((await page.locator("#splitLeft").textContent()).includes("SGGS:BSXZ"));
      await page.locator('#editShabad [data-line-id="SGGS:NPTC"]').click();
      await page.locator("#confirmReplace").check();
      await page.locator("#splitSummary").scrollIntoViewIfNeeded();
      await page.screenshot({path: `.tmp/editor-split-${name}.png`, fullPage: true});
      const splitEvent = await saveEdit();
      assert.equal(splitEvent.action, "split"); assert.equal(splitEvent.changes.length, 3);
      assert.deepEqual(splitEvent.changes.slice(0, 2).map((c) => [c.after.start_seconds, c.after.end_seconds]), [[0, 19], [19, 30]]);
      assert.equal(splitEvent.changes[1].after.candidates[0].line_id, "SGGS:NPTC");
      assert.equal(splitEvent.changes[2].after, null);
      assert.equal(await page.locator("#detailTimeline button[data-segment-id]").count(), 2);
      for (const [t, id] of [[3, "SGGS:BSXZ"], [22, "SGGS:NPTC"]]) {
        await page.locator("audio").evaluate((a, t) => { a.currentTime = t; }, t);
        await page.waitForSelector(`.shabad-line.active[data-line-id="${id}"]`);
      }
      await page.reload(); await page.waitForFunction(() => document.getElementById("audio").readyState >= 1);
      assert.equal(await page.locator("#detailTimeline button[data-segment-id]").count(), 2);
      await undoLatest();
      assert.deepEqual(await page.evaluate(() => selected.segments.map((s) => [s.segment_id, s.relative_start_seconds, s.relative_end_seconds])), originalSegments.map((s) => [s.segment_id, s.relative_start_seconds, s.relative_end_seconds]));

      await openFirst(); await page.locator("#mergeInterval").click();
      assert.equal(await page.locator("#mergeWith option").count(), 1);
      assert.equal(await page.locator("#confirmMergeGap").isVisible(), true);
      await page.locator("#confirmMergeGap").check();
      const merged = await saveEdit();
      assert.equal(merged.action, "merge"); assert.equal(merged.changes.length, 2);
      assert.equal(await page.locator("#detailTimeline button[data-segment-id]").count(), 1);
      await undoLatest();

      for (const [assignment, subtype] of [["outside_sggs", "ardaas"], ["outside_sggs", "dasam_granth"], ["outside_sggs", "bhai_gurdas_vaaran"], ["unclear_audio", ""], ["waheguru_chant", ""]]) {
        await openFirst();
        await page.locator("#editAssignment").selectOption(assignment);
        if (subtype) await page.locator("#outsideSource").selectOption(subtype);
        if (assignment === "unclear_audio") assert.equal(await page.locator("#editTiming").isDisabled(), true);
        const category = await saveEdit();
        assert.equal(category.after.assignment, assignment);
        assert.equal(category.after.outside_source, subtype);
        assert.deepEqual(category.after.candidates, []);
        assert.ok(await page.locator(`[data-segment-id="${primaryId}"]`).count() > 0);
        const exported = await (await page.request.get(`${info.origin}/api/repair-correction-examples?run_id=${info.run_id}`)).json();
        assert.equal(exported.category_examples.length, 1);
        assert.equal(exported.category_examples[0].use_as_sggs_negative, false);
        await undoLatest();
      }
      assert.equal(await page.locator("audio").count(), 1);
      assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth));
      assert.deepEqual(errors, []);
      console.log(`${name}: whole-clip split, explicit replacement, playhead labels, reload, atomic undo, same-label merge, gap confirmation, all category labels passed`);
      await page.close();
    }
    assert.deepEqual(await sourceHashes(), original, "Real repair evidence must remain unchanged");
    console.log("Real pilot JSON/JSONL hashes unchanged; all writes confined to temporary fixture.");
  } catch (e) {
    if (page && !page.isClosed()) await page.screenshot({ path: ".tmp/editor-failure.png", fullPage: true }).catch(() => {});
    throw e;
  } finally {
    await browser?.close(); server.kill("SIGTERM"); await once(server, "exit").catch(() => {}); lines.close();
  }
})().catch((error) => { console.error(error); process.exitCode = 1; });
