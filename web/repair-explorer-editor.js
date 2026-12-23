/* Inline corrections for the explorer's selected clip; audio remains shared. */
"use strict";
(() => {
  const dialog = $("labelEditor");
  let draft = null, busy = false, searchTimer, searchSerial = 0, shabadSerial = 0;
  let retryPayload = null, replayEnd = false;
  const uid = () => crypto.randomUUID?.() || [...crypto.getRandomValues(new Uint8Array(16))].map((v) => v.toString(16).padStart(2, "0")).join("");
  const describe = (value) => value ? `${value.candidates?.map((c) => `${c.gurmukhi} (${c.line_id})`).join(" / ") || assignmentName(value)} [${value.start_seconds.toFixed(2)} - ${value.end_seconds.toFixed(2)}s]` : "No interval";
  const changesOf = (event) => event.changes || [event];
  function message(text) { $("editError").textContent = text; $("editError").hidden = !text; }
  async function get(url) {
    const response = await fetch(url), value = await response.json();
    if (!response.ok || !value.ok) throw new Error(value.error || "Request failed");
    return value;
  }
  function refresh() {
    $("editLabel").disabled = !selected?.segments.length;
    $("addInterval").disabled = !selected;
    const history = (state?.correction_history || []).filter((e) => e.window_id === selected?.window_id).slice().reverse();
    $("historyCount").textContent = history.length; $("historyList").replaceChildren();
    if (!history.length) $("historyList").append(node("p", "muted", "No edits for this window."));
    for (const event of history) {
      const item = node("div", "history-entry");
      item.append(node("small", "", `${new Date(event.created_at).toLocaleString()} / ${friendly(event.action)}`));
      for (const change of changesOf(event)) item.append(node("p", "", `Before: ${describe(change.before)}`), node("p", "", `After: ${describe(change.after)}`));
      if (event.note) item.append(node("small", "", event.note));
      item.append(node("small", "", event.negative_line_ids.length ? `Explicit negatives: ${event.negative_line_ids.join(", ")}` : "No negative examples asserted"));
      const isLatest = changesOf(event).every((change) => state.corrections?.[event.window_id]?.[change.segment_id]?.event_id === event.event_id);
      if (isLatest && event.action !== "undo") {
        const undo = node("button", "command-button", "Undo edit"); undo.prepend(icon("undo-2"));
        undo.addEventListener("click", () => undoEvent(event, undo)); item.append(undo);
      }
      $("historyList").append(item);
    }
    icons();
  }
  function snapshot(segment) {
    if (!segment) return null;
    const event = state.corrections?.[selected.window_id]?.[segment.segment_id];
    return event?.after || { assignment: segment.candidates.length ? "line" : "uncertain",
      candidates: segment.candidates, start_seconds: segment.relative_start_seconds,
      end_seconds: segment.relative_end_seconds, timing_verified: false, audio_kind: "not_checked" };
  }
  function duration() { return Math.min(selected.end_seconds - selected.start_seconds, selected.decoded_duration_seconds || Infinity); }
  function initDraft(id) {
    audio.pause(); replayEnd = false; searchSerial++; shabadSerial++; retryPayload = null;
    const segment = selected.segments.find((s) => s.segment_id === id);
    const before = snapshot(segment);
    draft = { windowId: selected.window_id, segmentId: segment?.segment_id || `manual:${uid()}`,
      revision: state.corrections?.[selected.window_id]?.[id]?.event_id || null,
      windowRevision: (state.correction_history || []).filter((e) => e.window_id === selected.window_id).at(-1)?.event_id || null,
      operation: "correct", left: null,
      before, chosen: before?.candidates.find((c) => c.line_id.startsWith("SGGS:")) || null };
    $("editBefore").textContent = describe(before);
    $("editStart").value = Math.max(0, Math.min(before?.start_seconds ?? audio.currentTime, Math.max(0, duration() - .001))).toFixed(3);
    $("editEnd").value = Math.min(before?.end_seconds ?? duration(), duration()).toFixed(3);
    for (const name of ["editStart", "editEnd", "editSeek"]) $(name).max = duration();
    $("editAssignment").value = before?.assignment || "line";
    $("outsideSource").value = before?.outside_source || "other";
    $("editKind").value = before?.audio_kind || "not_checked";
    $("editTiming").checked = false; $("editListened").checked = false; $("editNegative").checked = false;
    $("confirmReplace").checked = false; $("confirmMergeGap").checked = false;
    $("mergeWith").replaceChildren();
    $("editSearch").value = ""; $("editNote").value = ""; $("searchStatus").textContent = "";
    $("editResults").replaceChildren(); $("editShabad").replaceChildren(); $("editShabadId").textContent = "";
    message(""); updateDraft();
    const sid = draft.chosen?.shabad_id || $("shabadChoice").value;
    if (sid) showShabad(sid);
  }
  function open(add = false) {
    if (!selected) return;
    audio.pause(); $("loop").checked = false; $("autoAdvance").checked = false;
    $("editorSource").textContent = `${selected.video_id} / broadcast ${clock(selected.start_seconds)} - ${clock(selected.end_seconds)}`;
    $("editInterval").replaceChildren();
    selected.segments.forEach((s, i) => {
      const option = node("option", "", `${i + 1}. ${s.relative_start_seconds.toFixed(1)} - ${s.relative_end_seconds.toFixed(1)}s / ${s.candidates[0]?.gurmukhi || assignmentName(s)}`);
      option.value = s.segment_id; $("editInterval").append(option);
    });
    const option = node("option", "", "New interval"); option.value = "new"; $("editInterval").append(option);
    $("editInterval").value = add ? "new" : (activeSegments(audio.currentTime)[0] || pinnedSegment || selected.segments[0])?.segment_id || "new";
    initDraft($("editInterval").value); dialog.showModal(); syncPlayer();
  }
  function close() {
    if (busy) return;
    audio.pause(); dialog.close(); clearTimeout(searchTimer); searchSerial++; shabadSerial++; draft = null; replayEnd = false;
  }
  function rejectedIds() {
    if (!draft?.chosen || draft.operation !== "correct" || $("editAssignment").value !== "line") return [];
    return (draft.before?.candidates || []).filter((c) => c.line_id.startsWith("SGGS:") && c.line_id !== draft.chosen.line_id &&
      c.gurmukhi !== draft.chosen.gurmukhi && !(c.normalized_gurmukhi && c.normalized_gurmukhi === draft.chosen.normalized_gurmukhi)).map((c) => c.line_id);
  }
  function updateDraft() {
    if (!draft) return;
    const assignment = $("editAssignment").value;
    const merge = draft.operation === "merge", split = draft.operation === "split";
    $("canonicalPicker").hidden = assignment !== "line" || merge;
    $("outsideSourceField").hidden = assignment !== "outside_sggs";
    $("outsideSource").disabled = merge; $("editAssignment").disabled = merge;
    $("editAfter").textContent = assignment === "line" ? (draft.chosen ? `${draft.chosen.gurmukhi} (${draft.chosen.line_id})` : "No line selected") : assignmentName(formValue());
    $("splitSummary").hidden = !split; $("mergeControls").hidden = !merge;
    $("timingLabel").textContent = split ? "I checked both boundaries of the right-side interval." : "I checked both interval boundaries.";
    $("confirmMergeGap").required = merge && !$("mergeGapField").hidden;
    $("cancelOperation").hidden = draft.operation === "correct";
    $("wholeClip").disabled = draft.operation !== "correct";
    $("splitInterval").disabled = draft.operation !== "correct";
    $("mergeInterval").disabled = draft.operation !== "correct" || !draft.before;
    for (const id of ["editStart", "editEnd", "setStart", "setEnd"]) $(id).disabled = merge;
    if (split) {
      draft.left.end_seconds = Number($("editStart").value);
      $("splitLeft").textContent = describe(draft.left);
    }
    $("negativeField").hidden = !rejectedIds().length;
    if ($("negativeField").hidden) $("editNegative").checked = false;
    $("editTiming").disabled = ["uncertain", "unclear_audio"].includes(assignment);
    if ($("editTiming").disabled) $("editTiming").checked = false;
    const replacements = replacementIds();
    const key = JSON.stringify([replacements, draft.left?.start_seconds ?? $("editStart").value, $("editEnd").value]);
    if (draft.replacementKey !== key) $("confirmReplace").checked = false;
    draft.replacementKey = key;
    $("replaceField").hidden = !replacements.length;
    $("confirmReplace").required = !!replacements.length;
    $("replaceSummary").textContent = `Replace ${replacements.length} overlapping interval(s). Their original labels and edits remain in history.`;
    for (const b of $("editShabad").children) b.setAttribute("aria-pressed", String(b.dataset.lineId === draft.chosen?.line_id));
  }
  function formValue() {
    const assignment = $("editAssignment").value;
    return { assignment, line_id: assignment === "line" ? draft.chosen?.line_id || "" : "",
      candidates: assignment === "line" && draft.chosen ? [draft.chosen] : [],
      outside_source: assignment === "outside_sggs" ? $("outsideSource").value : "",
      start_seconds: Number($("editStart").value), end_seconds: Number($("editEnd").value),
      timing_verified: $("editTiming").checked, audio_kind: $("editKind").value };
  }
  function replacementIds() {
    if (!draft || draft.operation === "merge") return [];
    const start = draft.left?.start_seconds ?? Number($("editStart").value), end = Number($("editEnd").value);
    return selected.segments.filter((s) => s.segment_id !== draft.segmentId && start < s.relative_end_seconds && end > s.relative_start_seconds).map((s) => s.segment_id);
  }
  function split() {
    const value = formValue(), at = Number(audio.currentTime.toFixed(3));
    if (value.assignment === "line" && !draft.chosen) { message("Choose the left-side line before splitting."); return; }
    if (!(value.start_seconds < at && at < value.end_seconds)) { message("Move the playhead inside this interval before splitting."); return; }
    audio.pause(); replayEnd = false; draft.left = value; draft.operation = "split";
    $("editStart").value = at; draft.chosen = null; $("editAssignment").value = "line";
    $("editTiming").checked = false; $("editNegative").checked = false; retryPayload = null;
    message(""); updateDraft();
  }
  function merge() {
    const identity = (v) => JSON.stringify([v.assignment, v.outside_source || "", v.candidates.map((c) => c.line_id).sort()]);
    const options = selected.segments.filter((s) => {
      if (s.segment_id === draft.segmentId || identity(snapshot(s)) !== identity(draft.before)) return false;
      const start = Math.min(draft.before.start_seconds, s.relative_start_seconds), end = Math.max(draft.before.end_seconds, s.relative_end_seconds);
      return !selected.segments.some((v) => ![s.segment_id, draft.segmentId].includes(v.segment_id) && start < v.relative_end_seconds && end > v.relative_start_seconds);
    });
    if (!options.length) { message("No other interval has the same label. Correct labels before merging."); return; }
    audio.pause(); replayEnd = false;
    draft.operation = "merge"; draft.chosen = draft.before.candidates[0] || null;
    $("editAssignment").value = draft.before.assignment; $("outsideSource").value = draft.before.outside_source || "other";
    $("mergeWith").replaceChildren();
    for (const s of options) { const o = node("option", "", describe(snapshot(s))); o.value = s.segment_id; $("mergeWith").append(o); }
    mergeChoice();
  }
  function mergeChoice() {
    const other = snapshot(selected.segments.find((s) => s.segment_id === $("mergeWith").value));
    const values = [draft.before, other].sort((a, b) => a.start_seconds - b.start_seconds);
    $("editStart").value = values[0].start_seconds; $("editEnd").value = Math.max(...values.map((v) => v.end_seconds));
    const gap = values[1].start_seconds > values[0].end_seconds + .001;
    $("mergeGapField").hidden = !gap; $("confirmMergeGap").required = gap; $("confirmMergeGap").checked = false;
    $("editTiming").checked = false; retryPayload = null; message(""); updateDraft();
  }
  function lineButton(line, action) {
    const b = node("button", "line-option", line.gurmukhi); b.type = "button"; b.lang = "pa"; b.dataset.lineId = line.line_id;
    b.append(node("small", "", `${line.line_id} / ${line.shabad_id}`)); b.addEventListener("click", action); return b;
  }
  async function showShabad(sid) {
    const serial = ++shabadSerial;
    try {
      const result = await get(`/api/canonical-shabad?${new URLSearchParams({ shabad_id: sid })}`);
      if (serial !== shabadSerial || !draft) return;
      $("editShabadId").textContent = sid; $("editShabad").replaceChildren();
      for (const line of result.lines) $("editShabad").append(lineButton(line, () => {
        draft.chosen = line; $("editNegative").checked = false; retryPayload = null; updateDraft();
      }));
      updateDraft();
      const active = $("editShabad").querySelector('[aria-pressed="true"]');
      if (active) $("editShabad").scrollTop = active.offsetTop - $("editShabad").offsetTop;
    } catch (e) { if (serial === shabadSerial && draft) message(e.message); }
  }
  async function search() {
    const query = $("editSearch").value.trim(), serial = ++searchSerial;
    $("editResults").replaceChildren();
    if (!query) { $("searchStatus").textContent = ""; return; }
    $("searchStatus").textContent = "Searching canonical corpus...";
    try {
      const data = await get(`/api/search-lines?${new URLSearchParams({ q: query, top_k: "30" })}`);
      if (serial !== searchSerial || !draft) return;
      const lines = data.results.filter((r) => r.line_id.startsWith("SGGS:"));
      $("searchStatus").textContent = `${lines.length} results`;
      for (const line of lines) $("editResults").append(lineButton(line, () => {
        draft.chosen = line; $("editNegative").checked = false; retryPayload = null; updateDraft(); showShabad(line.shabad_id);
      }));
    } catch (e) { if (serial === searchSerial && draft) $("searchStatus").textContent = e.message; }
  }
  function setBusy(value) {
    busy = value; $("editorFields").disabled = value;
    for (const id of ["closeEditor", "cancelEditor", "saveCorrection", "editPlay", "editReplay", "editSeek"]) $(id).disabled = value;
  }
  async function send(payload) {
    const response = await fetch("/api/repair-correction", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(payload) });
    const data = await response.json();
    if (!response.ok || !data.ok) throw new Error(data.error || "Could not save correction");
    return data;
  }
  async function reloadSaved() {
    try { refreshCorrectedViews(await get(`/api/repair-review-state?${new URLSearchParams({ run_id: state.run_id })}`)); }
    catch (e) { error(`Your edit was saved, but the view could not refresh: ${e.message}. Reload this page.`); }
  }
  async function save(event) {
    event.preventDefault(); if (busy || !draft) return;
    const assignment = $("editAssignment").value;
    if (assignment === "line" && !draft.chosen) { message("Select a canonical line first."); return; }
    const payload = retryPayload || { event_id: uid(), run_id: state.run_id, window_id: draft.windowId,
      segment_id: draft.segmentId, expected_revision: draft.revision, action: draft.operation,
      expected_window_revision: draft.windowRevision,
      repair_windows_sha256: state.summary.repair_windows_sha256, ...formValue(),
      listened: $("editListened").checked, note: $("editNote").value,
      ...(draft.operation === "split" ? { parts: [{ ...draft.left, timing_verified: false }, formValue()] } : {}),
      ...(draft.operation === "merge" ? { merge_segment_id: $("mergeWith").value, confirm_gap: $("confirmMergeGap").checked } : {}),
      replace_segment_ids: $("confirmReplace").checked ? replacementIds() : [],
      negative_line_ids: $("editNegative").checked ? rejectedIds() : [] };
    retryPayload = payload; setBusy(true); message(""); audio.pause();
    try {
      await send(payload); setBusy(false); close();
      $("correctionNotice").textContent = "Correction saved. Original evidence preserved.";
      await reloadSaved();
    } catch (e) { message(e.message); }
    finally { setBusy(false); }
  }
  async function undoEvent(event, button) {
    button.disabled = true;
    try {
      await send({ event_id: `undo_${event.event_id}`, run_id: state.run_id, window_id: event.window_id,
        segment_id: event.segment_id, expected_revision: event.event_id, action: "undo",
        repair_windows_sha256: state.summary.repair_windows_sha256 });
      $("correctionNotice").textContent = "Edit undone. Both changes remain in history."; await reloadSaved();
    } catch (e) { error(e.message); button.disabled = false; }
  }
  function syncPlayer() {
    if (!dialog.open) return;
    if (replayEnd && audio.currentTime >= Number($("editEnd").value)) { audio.pause(); replayEnd = false; }
    $("editSeek").value = audio.currentTime;
    $("editPosition").textContent = `${audio.currentTime.toFixed(1)} / ${duration().toFixed(1)}s`;
    const name = audio.paused ? "play" : "pause";
    if ($("editPlay").dataset.icon !== name) { $("editPlay").dataset.icon = name; $("editPlay").replaceChildren(icon(name)); icons(); }
  }
  function play(restart) {
    if (!audio.readyState) { message("Audio is still loading."); return; }
    if (!restart && !audio.paused) { audio.pause(); return; }
    const start = Number($("editStart").value), end = Number($("editEnd").value);
    if (restart || audio.currentTime < start || audio.currentTime >= end) audio.currentTime = start;
    message(""); replayEnd = true;
    audio.play().catch((e) => { if (e.name !== "AbortError" && dialog.open) message(e.message); });
  }
  $("editLabel").addEventListener("click", () => open()); $("addInterval").addEventListener("click", () => open(true));
  $("closeEditor").addEventListener("click", close); $("cancelEditor").addEventListener("click", close);
  dialog.addEventListener("cancel", (e) => { e.preventDefault(); close(); });
  $("editInterval").addEventListener("change", () => initDraft($("editInterval").value));
  $("editAssignment").addEventListener("change", updateDraft);
  $("outsideSource").addEventListener("change", updateDraft);
  $("splitInterval").addEventListener("click", split);
  $("mergeInterval").addEventListener("click", merge);
  $("mergeWith").addEventListener("change", mergeChoice);
  $("cancelOperation").addEventListener("click", () => initDraft($("editInterval").value));
  $("wholeClip").addEventListener("click", () => { $("editStart").value = 0; $("editEnd").value = duration(); $("editTiming").checked = false; retryPayload = null; updateDraft(); });
  for (const id of ["editStart", "editEnd"]) $(id).addEventListener("input", () => { $("editTiming").checked = false; updateDraft(); });
  $("editSearch").addEventListener("input", () => { clearTimeout(searchTimer); searchSerial++; searchTimer = setTimeout(search, 200); });
  $("editSearch").addEventListener("keydown", (e) => { if (e.key === "Enter") { e.preventDefault(); clearTimeout(searchTimer); search(); } });
  $("correctionForm").addEventListener("input", () => { retryPayload = null; });
  $("correctionForm").addEventListener("submit", save);
  $("editPlay").addEventListener("click", () => play(false)); $("editReplay").addEventListener("click", () => play(true));
  $("editSeek").addEventListener("input", () => { if (audio.readyState) { replayEnd = false; audio.currentTime = Number($("editSeek").value); } });
  for (const [button, input] of [["setStart", "editStart"], ["setEnd", "editEnd"]]) $(button).addEventListener("click", () => {
    $(input).value = Math.min(duration(), audio.currentTime).toFixed(3); retryPayload = null; $("editTiming").checked = false; updateDraft();
  });
  for (const event of ["timeupdate", "play", "pause", "seeked"]) audio.addEventListener(event, syncPlayer);
  window.KhojiEditor = { refresh }; refresh();
})();
