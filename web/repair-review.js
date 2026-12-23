const $ = (id) => document.getElementById(id);
const audio = $("audio");
const params = new URLSearchParams(location.search);
if (["all", "proposals", "excluded"].includes(params.get("queue"))) $("queueSelect").value = params.get("queue");
let state, windows = [], position = 0, selected = null, saving = false;
let pendingEvent = null;
const clock = (s) => `${Math.floor(s / 60)}:${String(Math.floor(s % 60)).padStart(2, "0")}`;
const title = (s) => s.replaceAll("_", " ");
const current = () => windows[position];

async function request(url, options) {
  const response = await fetch(url, options);
  const data = await response.json();
  if (!response.ok || !data.ok) throw new Error(data.error || "Request failed");
  return data;
}

function option(value, text) {
  const item = document.createElement("option"); item.value = value; item.textContent = text; return item;
}

async function load(runId = "") {
  try {
    state = await request(`/api/repair-review-state?${new URLSearchParams({ run_id: runId })}`);
    $("runSelect").replaceChildren(...state.runs.map((id) => option(id, id)));
    $("runSelect").value = state.run_id;
    const s = state.summary;
    $("summary").textContent = `${s.window_count} windows | ${s.proposed_segments} proposed intervals | ${s.changed_assignment_segments} changed assignments | Timing unverified`;
    filter();
  } catch (error) { $("summary").textContent = error.message; }
}

function filter() {
  const queue = $("queueSelect").value;
  windows = state.windows.filter((w) => queue === "all" || (queue === "proposals" ? w.status === "has_proposals" : w.status === "quarantined"));
  position = Math.max(0, windows.findIndex((w) => w.window_id === params.get("window_id")));
  $("windowSelect").replaceChildren(...windows.map((w, i) => option(String(i), `${i + 1}. ${w.video_id} | ${clock(w.start_seconds)} - ${clock(w.end_seconds)}`)));
  showWindow();
}

function showWindow() {
  audio.pause(); selected = null; pendingEvent = null;
  $("evidence").hidden = true; $("reveal").hidden = false;
  $("previous").disabled = position === 0;
  $("next").disabled = position >= windows.length - 1;
  $("windowSelect").value = String(position);
  const row = current();
  $("reveal").disabled = !row;
  if (!row) { audio.removeAttribute("src"); audio.load(); $("windowMeta").textContent = "No windows in this queue"; return; }
  audio.src = row.audio_url;
  $("windowMeta").textContent = `${position + 1} / ${windows.length} | ${title(row.status)} | ${row.teacher_provenance.model || "No cached audio judgment"}`;
  const url = new URL(location.href); url.searchParams.set("run_id", state.run_id); url.searchParams.set("window_id", row.window_id);
  history.replaceState(null, "", url);
  $("explorerLink").href = `/repair-explorer-prototype.html?${new URLSearchParams({ run_id: state.run_id, window_id: row.window_id })}`;
}

function reveal() {
  const row = current(); if (!row) return;
  $("evidence").hidden = false; $("reveal").hidden = true;
  $("teacher").textContent = row.cached_teacher_gurmukhi || "No transcript";
  $("caption").textContent = row.raw_caption_gurmukhi || "No captions";
  $("before").textContent = row.previous_sanitized_gurmukhi || "No prior words";
  $("reasons").textContent = row.reasons.map(title).join("; ");
  $("segments").replaceChildren();
  for (const segment of row.segments) {
    const button = document.createElement("button"); button.type = "button"; button.className = "repair-segment";
    button.dataset.segmentId = segment.segment_id;
    const text = document.createElement("span"); text.className = "segment-text"; text.lang = "pa";
    text.textContent = segment.candidates[0]?.supported_phrase || segment.caption_text;
    const meta = document.createElement("span"); meta.className = "segment-meta";
    meta.textContent = `${clock(segment.start_ms / 1000)} - ${clock(segment.end_ms / 1000)} | ${title(segment.status)}${segment.assignment_changed ? " | Changed" : ""}`;
    button.append(text, meta); button.addEventListener("click", () => selectSegment(segment, true));
    $("segments").append(button);
  }
  // A quarantined window is audited as an exclusion, not as a suggested SGGS label.
  const first = row.status === "has_proposals" ? row.segments.find((s) => ["proposed_line", "text_equivalent_ids"].includes(s.status)) : null;
  selectSegment(first, false);
}

function selectSegment(segment, seek) {
  selected = segment; pendingEvent = null;
  if (segment && seek) audio.currentTime = segment.relative_start_seconds;
  for (const button of $("segments").children) button.setAttribute("aria-pressed", String(button.dataset.segmentId === segment?.segment_id));
  $("shabad").replaceChildren();
  const candidate = segment?.candidates[0];
  $("shabadTitle").textContent = candidate ? candidate.shabad_id : "Shabad";
  for (const line of current().full_shabads[candidate?.shabad_id] || []) {
    const p = document.createElement("p"); p.className = "repair-line"; p.lang = "pa";
    const match = segment.candidates.find((c) => c.line_id === line.line_id);
    if (match) {
      p.classList.add("active");
      // Highlight the supported phrase, not invented word-level acoustic timing.
      const phrase = match.supported_phrase, index = line.gurmukhi.indexOf(phrase);
      if (index >= 0) { p.append(document.createTextNode(line.gurmukhi.slice(0, index))); const mark = document.createElement("mark"); mark.textContent = phrase; p.append(mark, document.createTextNode(line.gurmukhi.slice(index + phrase.length))); }
      else p.textContent = line.gurmukhi;
    } else p.textContent = line.gurmukhi;
    $("shabad").append(p);
  }
  const review = state.reviews[segment?.segment_id || current().window_id];
  $("selection").textContent = segment ? `${segment.candidate_line_ids.join(", ")} | Caption-estimated interval` : "Whole-window exclusion";
  $("selectedLine").textContent = candidate?.gurmukhi || "";
  $("listened").checked = !!review?.listened;
  $("timing").value = review?.timing || "not_checked";
  $("audioKind").value = review?.audio_kind || "not_checked";
  $("timing").disabled = !segment;
  $("note").value = review?.note || "";
  $("accept").textContent = segment ? "Line correct" : "Exclusion correct";
  $("reject").textContent = segment ? "Line wrong" : "Missed a line";
  $("saveStatus").textContent = review ? `Saved: ${title(review.decision)}; timing ${title(review.timing)}` : "Not audited";
  buttons();
}

function buttons() {
  const disabled = saving || !$("listened").checked;
  $("accept").disabled = disabled || (selected && !["proposed_line", "text_equivalent_ids"].includes(selected.status));
  $("reject").disabled = disabled; $("uncertain").disabled = disabled;
  $("previous").disabled = saving || position === 0; $("next").disabled = saving || position >= windows.length - 1;
  $("runSelect").disabled = saving; $("queueSelect").disabled = saving; $("windowSelect").disabled = saving;
  for (const id of ["listened", "note", "audioKind"]) $(id).disabled = saving;
  $("timing").disabled = saving || !selected;
  const intervalIndex = current()?.segments.indexOf(selected) ?? -1;
  $("previousInterval").disabled = saving || intervalIndex <= 0;
  $("nextInterval").disabled = saving || intervalIndex < 0 || intervalIndex >= current().segments.length - 1;
  $("replayInterval").disabled = saving || !current();
  for (const button of $("segments").children) button.disabled = saving;
}

async function save(kind) {
  const row = current(), segment = selected;
  const decisions = segment ? { accept: "line_correct", reject: "line_wrong", uncertain: "uncertain" } : { accept: "exclusion_correct", reject: "missed_line", uncertain: "uncertain" };
  const body = { run_id: state.run_id, window_id: row.window_id, segment_id: segment?.segment_id || "", decision: decisions[kind],
    timing: segment ? $("timing").value : "not_checked", audio_kind: $("audioKind").value, note: $("note").value, listened: $("listened").checked,
    repair_windows_sha256: state.summary.repair_windows_sha256 };
  const key = JSON.stringify(body);
  if (pendingEvent?.key !== key) {
    const id = typeof crypto.randomUUID === "function" ? crypto.randomUUID()
      : Array.from(crypto.getRandomValues(new Uint8Array(16)), (b) => b.toString(16).padStart(2, "0")).join("");
    pendingEvent = { key, id };
  }
  body.event_id = pendingEvent.id;
  saving = true; buttons(); $("saveStatus").textContent = "Saving...";
  try {
    const data = await request("/api/repair-review", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
    state.reviews[segment?.segment_id || row.window_id] = data.review;
    $("saveStatus").textContent = `Saved: ${title(data.review.decision)}; timing ${title(data.review.timing)}`;
    pendingEvent = null;
  } catch (error) { $("saveStatus").textContent = `Not saved: ${error.message}`; }
  finally { saving = false; buttons(); }
}

$("runSelect").addEventListener("change", () => load($("runSelect").value));
$("queueSelect").addEventListener("change", filter);
$("windowSelect").addEventListener("change", () => { position = Number($("windowSelect").value); showWindow(); });
$("previous").addEventListener("click", () => { position--; showWindow(); });
$("next").addEventListener("click", () => { position++; showWindow(); });
$("reveal").addEventListener("click", reveal);
$("listened").addEventListener("change", buttons);
$("previousInterval").addEventListener("click", () => selectSegment(current().segments[current().segments.indexOf(selected) - 1], true));
$("nextInterval").addEventListener("click", () => selectSegment(current().segments[current().segments.indexOf(selected) + 1], true));
$("replayInterval").addEventListener("click", () => {
  audio.currentTime = selected?.relative_start_seconds || 0;
  audio.play().catch((error) => { $("saveStatus").textContent = error.message; });
});
for (const id of ["accept", "reject", "uncertain"]) $(id).addEventListener("click", () => save(id));
audio.addEventListener("timeupdate", () => {
  for (const button of $("segments").children) {
    const segment = current()?.segments.find((s) => s.segment_id === button.dataset.segmentId);
    button.classList.toggle("playing", !!segment && audio.currentTime >= segment.relative_start_seconds && audio.currentTime < segment.relative_end_seconds);
  }
});
load(params.get("run_id") || "");
