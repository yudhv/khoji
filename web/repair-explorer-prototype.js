// Three views share one player and an effective overlay of human corrections.
"use strict";
const $ = (id) => document.getElementById(id);
const audio = $("audio");
const params = new URLSearchParams(location.search);
const views = ["timeline", "coverage", "similarity"];
const colors = { has_proposals: "#258369", quarantined: "#b4873c", changed: "#b45e77", audited: "#487ab2", corrected: "#735994" };
const sourceColors = ["#258369", "#b45e77", "#487ab2", "#b4873c", "#8666a2", "#498d94"];
let state, assets, windows = [], filtered = [], queue = [], selected = null;
let variant = views.includes(params.get("variant")) ? params.get("variant") : "timeline";
let selection = null, pinnedSegment = null, activeKey = "", renderSerial = 0, loadSerial = 0;
let colorBy = "status", mapMode = "select", timelineMode = "zoom";
const clock = (s) => {
  s = Math.max(0, Math.floor(s || 0));
  return s >= 3600 ? `${Math.floor(s / 3600)}:${String(Math.floor(s / 60) % 60).padStart(2, "0")}:${String(s % 60).padStart(2, "0")}` : `${Math.floor(s / 60)}:${String(s % 60).padStart(2, "0")}`;
};
const friendly = (value) => String(value || "").replaceAll("_", " ");
const assignmentName = (value) => (({ outside_sggs: "Outside SGGS", unclear_audio: "Unclear audio", waheguru_chant: "ਵਾਹਿਗੁਰੂ / chant", uncertain: "Uncertain line", unassigned: "Legacy unassigned / needs review" })[value.assignment] || "Uncertain line") + (value.outside_source ? ` / ${friendly(value.outside_source)}` : "");
const positive = (segment) => ["proposed_line", "text_equivalent_ids", "human_corrected"].includes(segment.status);
const escaped = (s) => String(s).replaceAll("&", "&amp;").replaceAll("<", "&lt;").replaceAll(">", "&gt;");
const node = (tag, className, text) => { const n = document.createElement(tag); if (className) n.className = className; if (text !== undefined) n.textContent = text; return n; };
function icon(name) { const n = node("i"); n.dataset.lucide = name; return n; }
function icons() { window.lucide?.createIcons(); }
function intervalLanes(segments) {
  const ends = [], lanes = new Map();
  for (const s of [...segments].sort((a, b) => a.relative_start_seconds - b.relative_start_seconds)) {
    let lane = ends.findIndex((end) => end <= s.relative_start_seconds);
    if (lane < 0) lane = ends.length;
    ends[lane] = s.relative_end_seconds; lanes.set(s.segment_id, lane);
  }
  return { lanes, count: Math.max(1, ends.length) };
}
function statusOf(w) {
  if (w.segments.some((s) => s.human_corrected)) return "corrected";
  if (state.reviews[w.window_id] || w.segments.some((s) => state.reviews[s.segment_id])) return "audited";
  if (w.status === "has_proposals" && w.segments.some((s) => positive(s) && s.assignment_changed)) return "changed";
  return w.status;
}
const statusName = (w) => ({ has_proposals: "Proposed", quarantined: "Quarantined", changed: "Changed", audited: "Audited", corrected: "Human edited" })[statusOf(w)];
function rebuildWindows() {
  const existing = new Map(windows.map((w) => [w.window_id, w]));
  windows = state.windows.map((source) => {
    const w = existing.get(source.window_id) || {};
    Object.assign(w, structuredClone(source));
    for (const [id, event] of Object.entries(state.corrections?.[w.window_id] || {})) {
      const value = event.after;
      if (!value) { w.segments = w.segments.filter((s) => s.segment_id !== id); continue; }
      // Undo to a machine proposal restores the immutable source interval verbatim.
      if (value.provenance === "machine_proposal") continue;
      let segment = w.segments.find((s) => s.segment_id === id);
      if (!segment) { segment = { segment_id: id, caption_text: "", previous_line_ids: [] }; w.segments.push(segment); }
      Object.assign(segment, {
        candidates: structuredClone(value.candidates), candidate_line_ids: value.candidates.map((c) => c.line_id),
        relative_start_seconds: value.start_seconds, relative_end_seconds: value.end_seconds,
        start_ms: (w.start_seconds + value.start_seconds) * 1000, end_ms: (w.start_seconds + value.end_seconds) * 1000,
        status: value.assignment === "line" ? "human_corrected" : `human_${value.assignment}`,
        human_corrected: true, timing_verified: value.timing_verified,
        assignment: value.assignment, outside_source: value.outside_source || "",
        timing_status: value.timing_verified ? "human_checked_interval" : "human_line_timing_unverified",
        assignment_changed: false,
      });
      for (const c of value.candidates) if (state.correction_shabads?.[c.shabad_id]) w.full_shabads[c.shabad_id] = state.correction_shabads[c.shabad_id];
    }
    w.segments.sort((a, b) => a.relative_start_seconds - b.relative_start_seconds);
    w.searchText = [w.window_id, w.raw_caption_gurmukhi, w.cached_teacher_gurmukhi, ...w.segments.flatMap((s) => s.candidates.flatMap((c) => [c.line_id, c.shabad_id, c.gurmukhi]))].join(" ").toLocaleLowerCase();
    return w;
  }).sort((a, b) => a.video_id.localeCompare(b.video_id) || a.start_seconds - b.start_seconds);
}
function refreshCorrectedViews(data) {
  const time = audio.currentTime, playing = !audio.paused, id = pinnedSegment?.segment_id;
  state = data; rebuildWindows();
  // Keep the selected clip and playhead even when an edit removes it from a filter.
  filtered = windows.filter(matchesFilters); selection = null;
  setQueue(filtered.map((window) => ({ window })), "Audio windows");
  if (selected) chooseWindow(selected, { segment: selected.segments.find((s) => s.segment_id === id), position: time, play: playing });
  renderView();
}
const recordingIds = () => [...new Set(windows.map((w) => w.video_id))];
const recordingName = (id) => `Recording ${String(recordingIds().indexOf(id) + 1).padStart(2, "0")}`;
function syncURL() {
  const url = new URL(location.href); url.searchParams.set("variant", variant);
  if (state) url.searchParams.set("run_id", state.run_id);
  if (selected) url.searchParams.set("window_id", selected.window_id); else url.searchParams.delete("window_id");
  history.replaceState(null, "", url);
}
function error(message) { $("error").textContent = message; $("error").hidden = !message; }
function setView(view) {
  variant = view; syncURL();
  for (const button of document.querySelectorAll("[data-view]")) button.setAttribute("aria-selected", String(button.dataset.view === view));
  for (const name of views) $(`${name}View`).hidden = name !== view;
  $("variantLabel").textContent = `${String(views.indexOf(view) + 1).padStart(2, "0")} / ${view[0].toUpperCase() + view.slice(1)}`;
  // A view switch changes representation only; current audio and playlist survive.
  if (state) renderView();
}
function matchesFilters(w) {
  const query = $("search").value.trim().toLocaleLowerCase();
  const source = $("recordingFilter").value, status = $("statusFilter").value;
  if (source && w.video_id !== source) return false;
  if (status === "changed" && !w.segments.some((s) => positive(s) && s.assignment_changed)) return false;
  if (status === "reviewed" && statusOf(w) !== "audited") return false;
  if (status === "corrected" && statusOf(w) !== "corrected") return false;
  if (["has_proposals", "quarantined"].includes(status) && w.status !== status) return false;
  return !query || w.searchText.includes(query);
}
function applyFilters() {
  filtered = windows.filter(matchesFilters);
  selection = null;
  setQueue(filtered.map((w) => ({ window: w })), "Audio windows");
  if (!selected || !filtered.includes(selected)) chooseWindow(filtered[0] || null);
  renderView();
}
function setQueue(entries, title) {
  queue = entries; $("queueTitle").textContent = title;
  $("queueMeta").textContent = `${entries.length} ${entries.some((e) => e.segment) ? "intervals" : "windows"} / ${new Set(entries.map((e) => e.window.video_id)).size} recordings`;
  $("clearSelection").hidden = !selection;
  renderQueue();
}
function renderQueue() {
  $("queue").replaceChildren();
  if (!queue.length) $("queue").append(node("p", "empty", "No audio windows match this selection."));
  queue.forEach((entry, index) => {
    const w = entry.window, s = entry.segment;
    const b = node("button", "queue-row"); b.type = "button"; b.dataset.windowId = w.window_id; b.dataset.queueIndex = index;
    b.classList.toggle("selected", selected === w && (!s || s.segment_id === pinnedSegment?.segment_id));
    b.setAttribute("aria-label", `${recordingName(w.video_id)}, ${clock(s ? s.start_ms / 1000 : w.start_seconds)}`);
    const emblem = node("span", "row-icon"); emblem.append(icon(selected === w ? "audio-lines" : "play"));
    const info = node("span");
    const candidate = s?.candidates[0] || w.segments.find(positive)?.candidates[0];
    const category = s?.human_corrected ? s : w.segments.find((item) => item.human_corrected);
    const text = candidate?.gurmukhi || (category ? assignmentName(category) : w.raw_caption_gurmukhi) || "No caption text";
    const title = node("strong", "", text); title.lang = "pa";
    info.append(title, node("small", "", `${recordingName(w.video_id)} / ${clock(s ? s.start_ms / 1000 : w.start_seconds)} - ${clock(s ? s.end_ms / 1000 : w.end_seconds)}${candidate ? ` / ${candidate.line_id}` : ""}`));
    b.append(emblem, info, node("span", "row-status", statusName(w)));
    b.addEventListener("click", () => chooseWindow(w, { segment: s, play: true }));
    $("queue").append(b);
  });
  updateTransport(); icons();
}
function queueIndex() { return queue.findIndex((e) => e.window === selected && (!e.segment || e.segment.segment_id === pinnedSegment?.segment_id)); }
function updateTransport() {
  const i = queueIndex();
  $("previous").disabled = i <= 0;
  $("next").disabled = i < 0 || i >= queue.length - 1;
  $("replay").disabled = !selected;
  $("loop").disabled = !selected;
}
function nextWindow(direction, play = !audio.paused) {
  const index = queueIndex();
  if (index < 0) return;
  const entry = queue[index + direction];
  if (entry) chooseWindow(entry.window, { segment: entry.segment, play });
}
function chooseWindow(w, { segment = null, play = false, position = null } = {}) {
  const serial = ++loadSerial;
  const changed = selected !== w;
  selected = w; pinnedSegment = segment; activeKey = "";
  window.KhojiEditor?.refresh();
  if (!w) {
    audio.pause(); audio.removeAttribute("src"); audio.load();
    $("clipTitle").textContent = "No window selected"; $("clipMeta").textContent = "";
    $("playingTitle").textContent = "No window selected"; $("playingMeta").textContent = "";
    for (const id of ["shabad", "intervals", "shabadChoice"]) $(id).replaceChildren();
    for (const id of ["teacher", "captions", "reasons", "currentPhrase", "position", "selectionStatus"]) $(id).textContent = "";
    $("waveSeek").disabled = true; $("auditClip").hidden = true; drawWave(); renderDetail(); syncURL(); renderQueue(); return;
  }
  const seek = position ?? segment?.relative_start_seconds ?? 0;
  const ready = () => {
    if (serial !== loadSerial) return;
    audio.currentTime = Math.min(seek, Math.max(0, audio.duration - .01));
    tick();
    if (play) audio.play().catch((e) => error(`Playback could not start: ${e.message}`));
  };
  if (changed) { audio.pause(); audio.onloadedmetadata = ready; audio.src = w.audio_url; audio.load(); }
  else if (audio.readyState >= 1) ready();
  else audio.onloadedmetadata = ready;
  $("clipTitle").textContent = `${recordingName(w.video_id)} / ${clock(w.start_seconds)}`;
  $("clipMeta").textContent = `${w.video_id} / ${clock(w.start_seconds)} - ${clock(w.end_seconds)}`;
  $("selectionStatus").textContent = statusName(w);
  $("selectionStatus").classList.toggle("excluded", w.status === "quarantined");
  $("playingTitle").textContent = `${recordingName(w.video_id)} / ${clock(w.start_seconds)}`;
  $("playingMeta").textContent = `${w.video_id} / ${statusName(w)}`;
  $("teacher").textContent = w.cached_teacher_gurmukhi || "No cached transcript";
  $("captions").textContent = w.raw_caption_gurmukhi || "No captions";
  $("reasons").textContent = w.reasons.map(friendly).join("; ") || "Caption / audio phrase agreement";
  $("auditClip").hidden = false;
  $("auditClip").href = `/repair-review?${new URLSearchParams({ run_id: state.run_id, window_id: w.window_id, queue: "all" })}`;
  $("waveSeek").disabled = false; $("waveSeek").max = w.decoded_duration_seconds || 30;
  $("intervals").replaceChildren();
  const duration = w.end_seconds - w.start_seconds;
  const layout = intervalLanes(w.segments);
  $("intervals").style.height = `${layout.count * 28}px`;
  w.segments.forEach((s, i) => {
    const b = node("button", positive(s) ? "" : "diagnostic", String(i + 1));
    b.type = "button"; b.dataset.segmentId = s.segment_id;
    b.style.left = `${Math.max(0, s.relative_start_seconds / duration * 100)}%`;
    b.style.width = `${Math.max(.4, (s.relative_end_seconds - s.relative_start_seconds) / duration * 100)}%`;
    b.style.top = `${layout.lanes.get(s.segment_id) * 28}px`;
    const text = s.human_corrected ? s.candidates[0]?.gurmukhi || assignmentName(s) : s.caption_text;
    b.title = `${clock(s.relative_start_seconds)} - ${clock(s.relative_end_seconds)} / ${text}`;
    b.setAttribute("aria-label", `Interval ${i + 1}: ${text}`);
    b.addEventListener("click", () => chooseWindow(w, { segment: s, play: !audio.paused }));
    $("intervals").append(b);
  });
  $("shabadChoice").replaceChildren();
  for (const id of Object.keys(w.full_shabads)) {
    const o = node("option", "", id); o.value = id; $("shabadChoice").append(o);
  }
  $("shabadChoice").disabled = !Object.keys(w.full_shabads).length;
  updateReader(seek, true); drawWave(); renderDetail(); renderQueue(); syncURL();
}
function activeSegments(time) { return selected?.segments.filter((s) => time >= s.relative_start_seconds && time < s.relative_end_seconds) || []; }
function updateReader(time, force = false) {
  if (!selected) return;
  const active = activeSegments(time), key = active.map((s) => s.segment_id).join("|");
  if (!force && key === activeKey) return;
  activeKey = key;
  const candidates = active.flatMap((s) => s.candidates);
  const current = $("shabadChoice").value;
  if (candidates.length && !candidates.some((c) => c.shabad_id === current)) $("shabadChoice").value = candidates[0].shabad_id;
  const shabadId = $("shabadChoice").value;
  const lines = selected.full_shabads[shabadId] || [];
  $("currentPhrase").textContent = active.length ? active.map((s) => s.human_corrected ? (s.candidates[0]?.gurmukhi || assignmentName(s)) : s.caption_text).join(" / ") : "No mapped phrase at this position";
  const diagnostic = active.some((s) => !positive(s));
  $("timingStatus").textContent = diagnostic ? "Diagnostic match / timing unverified" : candidates.length > 1 ? "Candidate IDs / timing unverified" : "Caption-estimated timing";
  if (active.some((s) => s.human_corrected)) $("timingStatus").textContent = active.every((s) => s.timing_verified) ? "Human-checked interval / no word alignment" : "Human-edited line / timing unverified";
  $("shabad").replaceChildren();
  if (!lines.length) $("shabad").append(node("p", "empty", "No canonical assignment for this window."));
  for (const line of lines) {
    const matches = candidates.filter((c) => c.line_id === line.line_id);
    const p = node("p", "shabad-line" + (matches.length ? " active" : "")); p.lang = "pa"; p.dataset.lineId = line.line_id;
    const words = line.gurmukhi.split(/\s+/);
    words.forEach((word, index) => {
      const marked = matches.some((c) => c.word_ranges.some(([a, b]) => index >= a && index < b));
      p.append(marked ? node("mark", "", word) : document.createTextNode(word));
      if (index < words.length - 1) p.append(document.createTextNode(" "));
    });
    p.append(node("span", "line-id", line.line_id)); $("shabad").append(p);
  }
  const activeLine = $("shabad").querySelector(".active");
  if (activeLine) $("shabad").scrollTop = Math.max(0, activeLine.offsetTop - $("shabad").offsetTop - $("shabad").clientHeight / 3);
  for (const b of $("intervals").children) b.classList.toggle("active", active.some((s) => s.segment_id === b.dataset.segmentId));
}
function drawWave() {
  const canvas = $("waveform"), rect = canvas.getBoundingClientRect(), ratio = devicePixelRatio || 1;
  canvas.width = Math.max(1, Math.round(rect.width * ratio)); canvas.height = 84 * ratio;
  const ctx = canvas.getContext("2d"); ctx.scale(ratio, ratio); ctx.clearRect(0, 0, rect.width, 84);
  const data = selected && assets?.byId[selected.window_id];
  if (!data) { ctx.fillStyle = "#65706e"; ctx.font = "11px system-ui"; ctx.fillText(selected ? "Waveform unavailable" : "No audio selected", 12, 43); return; }
  const t = audio.currentTime || 0, progress = t / data.duration;
  const peak = Math.max(.02, ...data.waveform.flat().map(Math.abs));
  const step = rect.width / data.waveform.length;
  data.waveform.forEach(([lo, hi], i) => {
    ctx.fillStyle = i / data.waveform.length < progress ? "#258369" : "#a9c1b4";
    ctx.fillRect(i * step, 42 - hi / peak * 35, Math.max(1, step * .65), Math.max(1, (hi - lo) / peak * 35));
  });
  ctx.fillStyle = "#263730"; ctx.fillRect(rect.width * progress, 0, 1.5, 84);
}
function tick() {
  if (!selected) return;
  const time = audio.currentTime || 0;
  const range = pinnedSegment;
  if ($("loop").checked && range && time >= range.relative_end_seconds) { audio.currentTime = range.relative_start_seconds; return; }
  if ($("autoAdvance").checked && range && time >= range.relative_end_seconds && !audio.paused) {
    if (queueIndex() < queue.length - 1) nextWindow(1, true); else audio.pause();
    return;
  }
  $("waveSeek").value = time;
  $("position").textContent = `${clock(time)} / ${clock(selected.decoded_duration_seconds)}`;
  updateReader(time); drawWave(); updateDetail(time);
}
function updateDetail(time) {
  if (!selected) return;
  const active = activeSegments(time);
  for (const b of $("detailTimeline").querySelectorAll("button[data-segment-id]")) b.classList.toggle("active", active.some((s) => s.segment_id === b.dataset.segmentId));
  for (const cursor of $("detailTimeline").querySelectorAll(".detail-cursor")) cursor.style.left = `${Math.min(100, time / (selected.end_seconds - selected.start_seconds) * 100)}%`;
}
function renderDetail() {
  const host = $("detailTimeline"); host.replaceChildren();
  let gap = 0, overlap = 0, depth = 0, previous = 0;
  if (selected) {
    const duration = selected.decoded_duration_seconds || selected.end_seconds - selected.start_seconds;
    const edges = [[0, 0], [duration, 0]];
    for (const s of selected.segments) edges.push([Math.min(duration, Math.max(0, s.relative_start_seconds)), 1], [Math.min(duration, Math.max(0, s.relative_end_seconds)), -1]);
    for (const [time, delta] of edges.sort((a, b) => a[0] - b[0])) {
      if (!depth) gap += time - previous;
      if (depth > 1) overlap += time - previous;
      depth += delta; previous = time;
    }
  }
  $("detailMeta").textContent = selected ? `${clock(selected.start_seconds)} / ${gap.toFixed(1)}s unlabeled / ${overlap.toFixed(1)}s overlapping` : "";
  if (!selected?.segments.length) { host.append(node("p", "empty", "No mapped intervals in this window.")); return; }
  const duration = selected.end_seconds - selected.start_seconds;
  const rows = new Map();
  for (const s of selected.segments) for (const c of (s.candidates.length ? s.candidates : [{ line_id: `category:${s.assignment || "uncertain"}:${s.outside_source || ""}`, gurmukhi: assignmentName(s) }])) {
    if (!rows.has(c.line_id)) rows.set(c.line_id, { candidate: c, segments: [] });
    rows.get(c.line_id).segments.push(s);
  }
  for (const { candidate, segments } of rows.values()) {
    const row = node("div", "detail-row"), label = node("div", "detail-label", candidate.gurmukhi); label.lang = "pa";
    label.append(node("small", "", candidate.line_id));
    const track = node("div", "detail-track");
    const layout = intervalLanes(segments);
    track.style.height = `${layout.count * 28 + 10}px`;
    for (const s of segments) {
      const text = s.human_corrected ? candidate.gurmukhi : s.caption_text;
      const b = node("button", positive(s) ? "" : "diagnostic", text);
      b.title = `${text} / ${s.relative_start_seconds.toFixed(2)} - ${s.relative_end_seconds.toFixed(2)}s / ${s.timing_verified ? "Human-checked boundaries" : "Timing unverified"}`;
      b.setAttribute("aria-label", b.title); b.dataset.segmentId = s.segment_id;
      b.style.left = `${s.relative_start_seconds / duration * 100}%`;
      b.style.width = `${Math.max(.4, (s.relative_end_seconds - s.relative_start_seconds) / duration * 100)}%`;
      b.style.top = `${8 + layout.lanes.get(s.segment_id) * 28}px`;
      b.addEventListener("click", () => chooseWindow(selected, { segment: s, play: true }));
      track.append(b);
    }
    track.append(node("span", "detail-cursor")); row.append(label, track); host.append(row);
  }
  const axisRow = node("div", "detail-row"), axis = node("div", "detail-axis");
  for (const fraction of [0, 1 / 3, 2 / 3, 1]) axis.append(node("span", "", clock(duration * fraction)));
  axisRow.append(node("span"), axis); host.append(axisRow);
  updateDetail(audio.currentTime || 0);
}
function plotLayout(height, extra = {}) {
  return { height, autosize: true, paper_bgcolor: "#f8faf9", plot_bgcolor: "#f8faf9", font: { family: "system-ui, sans-serif", color: "#65706e", size: 10 },
    margin: { l: 72, r: 15, t: 12, b: 40 }, showlegend: false, hoverlabel: { bgcolor: "#fff", font: { color: "#222b29", size: 12 } }, ...extra };
}
const plotConfig = { responsive: true, displaylogo: false, displayModeBar: false, scrollZoom: false };
function toolButton(name, title, action) {
  const b = node("button", "icon-button"); b.title = title; b.setAttribute("aria-label", title); b.append(icon(name)); b.addEventListener("click", action); return b;
}
function legend(items) {
  $("legend").replaceChildren();
  for (const [label, color] of items) { const s = node("span"); const swatch = node("i", "swatch"); swatch.style.background = color; s.append(swatch, document.createTextNode(label)); $("legend").append(s); }
}
async function renderView() {
  const serial = ++renderSerial;
  const currentView = variant;
  $("visualization").setAttribute("aria-busy", "true");
  $("viewControls").replaceChildren();
  try {
    if (currentView === "timeline") await renderTimeline(serial);
    if (currentView === "coverage") renderCoverage();
    if (currentView === "similarity") await renderSimilarity(serial);
    icons();
  } catch (e) { error(`Could not render view: ${e.message}`); }
  finally { if (serial === renderSerial) $("visualization").setAttribute("aria-busy", "false"); }
}
async function renderTimeline(serial) {
  renderDetail();
  $("viewTitle").textContent = "Recording timeline";
  $("viewMeta").textContent = `${filtered.length} sampled windows / gaps are unsampled`;
  legend([["Proposed", colors.has_proposals], ["Changed", colors.changed], ["Quarantined", colors.quarantined], ["Audited", colors.audited], ["Human edited", colors.corrected]]);
  $("viewControls").append(toolButton("zoom-in", "Zoom into time range", () => { timelineMode = "zoom"; renderView(); }), toolButton("box-select", "Select windows", () => { timelineMode = "select"; renderView(); }), toolButton("maximize", "Reset timeline", () => { timelineMode = "zoom"; renderView(); }));
  const ids = [...new Set(filtered.map((w) => w.video_id))];
  const duration = Math.max(3600, ...filtered.map((w) => w.end_seconds));
  const ticks = Array.from({ length: Math.ceil(duration / 3600) + 1 }, (_, i) => i * 3600);
  const traces = Object.keys(colors).map((status) => {
    const rows = filtered.filter((w) => statusOf(w) === status);
    return { type: "scatter", mode: "markers", x: rows.map((w) => (w.start_seconds + w.end_seconds) / 2), y: rows.map((w) => ids.indexOf(w.video_id)),
      customdata: rows.map((w) => w.window_id), text: rows.map((w) => `${escaped(recordingName(w.video_id))}<br>${clock(w.start_seconds)} - ${clock(w.end_seconds)}<br>${statusName(w)}`),
      marker: { color: colors[status], size: 13, symbol: "square", line: { color: "#fff", width: 1 } }, hovertemplate: "%{text}<extra></extra>" };
  });
  const div = $("timelinePlot");
  await Plotly.react(div, traces, plotLayout(Math.max(230, ids.length * 39 + 66), {
    dragmode: timelineMode, xaxis: { range: [-duration * .015, duration * 1.025], tickvals: ticks, ticktext: ticks.map(clock), gridcolor: "#e0e6e2", zeroline: false, title: { text: "Broadcast time", font: { size: 10 } } },
    yaxis: { tickvals: ids.map((_, i) => i), ticktext: ids.map(recordingName), range: [ids.length - .4, -.6], gridcolor: "#e0e6e2", zeroline: false, fixedrange: true },
  }), plotConfig);
  if (serial !== renderSerial) return;
  div.removeAllListeners("plotly_click"); div.removeAllListeners("plotly_selected");
  div.on("plotly_click", (event) => {
    const w = filtered.find((r) => r.window_id === event.points?.[0]?.customdata);
    if (!w) return;
    if (!queue.some((entry) => entry.window === w)) { selection = null; setQueue(filtered.map((window) => ({ window })), "Audio windows"); }
    chooseWindow(w, { play: true });
  });
  div.on("plotly_selected", (event) => selectPoints(event, "Timeline selection"));
}
function selectPoints(event, title) {
  if (!event?.points) return;
  const ids = new Set(event.points.map((p) => p.customdata));
  selection = { type: "points", ids };
  setQueue(filtered.filter((w) => ids.has(w.window_id)).map((w) => ({ window: w })), title);
}
function coverageRows() {
  const rows = new Map();
  for (const w of filtered) for (const s of w.segments.filter(positive)) for (const c of s.candidates) {
    if (!c.line_id.startsWith("SGGS:")) continue;
    if (!rows.has(c.line_id)) rows.set(c.line_id, { ...c, entries: [] });
    rows.get(c.line_id).entries.push({ window: w, segment: s });
  }
  return [...rows.values()].sort((a, b) => a.shabad_id.localeCompare(b.shabad_id) || a.line_order - b.line_order);
}
function renderCoverage() {
  const rows = coverageRows(), sources = [...new Set(filtered.map((w) => w.video_id))];
  $("viewTitle").textContent = "Canonical coverage";
  $("viewMeta").textContent = `${rows.length} candidate lines / ${sources.length} recordings / estimated seconds`;
  legend([["Proposed duration", "#6da88b"], ["Ambiguous ID", "#c4a052"]]);
  const table = $("coverageTable"); table.replaceChildren();
  $("coverageEmpty").hidden = rows.length > 0; table.hidden = !rows.length;
  const head = node("thead"), hr = node("tr"); hr.append(node("th", "", "Canonical line"));
  sources.forEach((id) => { const th = node("th", "", recordingName(id)); th.title = id; hr.append(th); }); head.append(hr); table.append(head);
  const body = node("tbody");
  for (const row of rows) {
    const tr = node("tr"), name = node("td"), b = node("button", "canonical-row", row.gurmukhi); b.lang = "pa";
    b.append(node("small", "", `${row.line_id} / ${row.shabad_id} / ${new Set(row.entries.map((e) => e.window.video_id)).size} recordings`));
    b.setAttribute("aria-pressed", String(selection?.lineId === row.line_id && !selection.source));
    b.addEventListener("click", () => selectCoverage(row, null)); name.append(b); tr.append(name);
    for (const id of sources) {
      const td = node("td"), entries = row.entries.filter((e) => e.window.video_id === id);
      if (entries.length) {
        const duration = entries.reduce((sum, e) => sum + e.segment.relative_end_seconds - e.segment.relative_start_seconds, 0);
        const ambiguous = entries.some((e) => e.segment.candidate_line_ids.length > 1);
        const cell = node("button", "coverage-cell" + (ambiguous ? " ambiguous" : ""), `${duration.toFixed(1)}s`);
        cell.dataset.lineId = row.line_id; cell.dataset.source = id;
        cell.title = `${row.line_id} / ${id} / ${entries.length} intervals${ambiguous ? " / ambiguous canonical ID" : ""}`;
        cell.setAttribute("aria-label", `${row.line_id}, ${recordingName(id)}, ${duration.toFixed(1)} seconds${ambiguous ? ", ambiguous ID" : ""}`);
        cell.setAttribute("aria-pressed", String(selection?.lineId === row.line_id && selection.source === id));
        if (!ambiguous) cell.style.background = `rgba(37,131,105,${Math.min(.55, .12 + duration / 100)})`;
        cell.addEventListener("click", () => selectCoverage(row, id)); td.append(cell);
      } else td.append(node("span", "coverage-none", "·"));
      tr.append(td);
    }
    body.append(tr);
  }
  table.append(body);
}
function selectCoverage(row, source) {
  selection = { type: "coverage", lineId: row.line_id, source };
  const entries = row.entries.filter((e) => !source || e.window.video_id === source);
  setQueue(entries, `${row.line_id} / renditions`);
  if (entries[0]) chooseWindow(entries[0].window, { segment: entries[0].segment, play: true });
  renderCoverage();
}
async function renderSimilarity(serial) {
  $("viewTitle").textContent = "Acoustic similarity";
  $("viewMeta").textContent = assets ? `${filtered.length} windows / log-mel features / PCA / not model embeddings` : "No acoustic features for this repair run";
  $("similarityUnavailable").hidden = !!assets; $("similarityPlot").hidden = !assets;
  if (!assets) { legend([]); return; }
  const ids = recordingIds();
  const colorSelect = node("select"); colorSelect.setAttribute("aria-label", "Map color");
  for (const [value, text] of [["status", "By status"], ["source", "By recording"]]) { const o = node("option", "", text); o.value = value; colorSelect.append(o); }
  colorSelect.value = colorBy; colorSelect.addEventListener("change", () => { colorBy = colorSelect.value; renderView(); });
  $("viewControls").append(colorSelect, toolButton("lasso", "Lasso windows", () => { mapMode = "lasso"; renderView(); }), toolButton("box-select", "Box-select windows", () => { mapMode = "select"; renderView(); }), toolButton("maximize", "Reset map", () => renderView()));
  const groups = colorBy === "status" ? Object.keys(colors) : ids;
  legend(groups.map((g, i) => [colorBy === "status" ? ({ has_proposals: "Proposed", quarantined: "Quarantined", changed: "Changed", audited: "Audited" })[g] : recordingName(g), colorBy === "status" ? colors[g] : sourceColors[i % sourceColors.length]]));
  const traces = groups.map((g, i) => {
    const rows = filtered.filter((w) => assets.byId[w.window_id] && (colorBy === "status" ? statusOf(w) : w.video_id) === g);
    return { type: "scatter", mode: "markers", x: rows.map((w) => assets.byId[w.window_id].point[0]), y: rows.map((w) => assets.byId[w.window_id].point[1]), customdata: rows.map((w) => w.window_id),
      text: rows.map((w) => `${recordingName(w.video_id)} / ${clock(w.start_seconds)}<br>${statusName(w)}`), hovertemplate: "%{text}<extra></extra>",
      marker: { size: 13, color: colorBy === "status" ? colors[g] : sourceColors[i % sourceColors.length], opacity: .85, line: { color: "#fff", width: 1.5 } }, selected: { marker: { opacity: 1, size: 16 } }, unselected: { marker: { opacity: .2 } } };
  });
  const div = $("similarityPlot");
  await Plotly.react(div, traces, plotLayout(innerWidth < 760 ? 360 : 460, { dragmode: mapMode, margin: { l: 42, r: 10, t: 12, b: 40 },
    xaxis: { title: { text: `PC1 / ${(assets.explained_variance_ratio[0] * 100).toFixed(1)}% variance`, font: { size: 10 } }, gridcolor: "#e3e9e5", zeroline: false },
    yaxis: { title: { text: "PC2", font: { size: 10 } }, gridcolor: "#e3e9e5", zeroline: false },
  }), plotConfig);
  if (serial !== renderSerial) return;
  div.removeAllListeners("plotly_click"); div.removeAllListeners("plotly_selected");
  div.on("plotly_selected", (event) => selectPoints(event, "Map selection"));
  div.on("plotly_click", (event) => {
    const w = filtered.find((r) => r.window_id === event.points?.[0]?.customdata); if (!w) return;
    const neighbors = assets.byId[w.window_id].neighbors.map((id) => filtered.find((r) => r.window_id === id)).filter(Boolean);
    selection = { type: "neighbors", windowId: w.window_id };
    setQueue([w, ...neighbors].map((window) => ({ window })), "Acoustic neighbors"); chooseWindow(w, { play: true });
  });
}
async function load() {
  try {
    const response = await fetch(`/api/repair-review-state?${new URLSearchParams({ run_id: params.get("run_id") || "" })}`);
    const data = await response.json(); if (!response.ok || !data.ok) throw new Error(data.error || "Could not load repair data");
    state = data;
    rebuildWindows();
    $("exportCorrections").href = `/api/repair-correction-examples?${new URLSearchParams({ run_id: state.run_id })}`;
    const featureResponse = await fetch(`/explorer-cache/${encodeURIComponent(data.run_id)}.json`);
    if (featureResponse.ok) {
      const candidate = await featureResponse.json();
      if (candidate.signature.manifest_sha256 === data.summary.repair_windows_sha256 && candidate.windows.length === windows.length && candidate.windows.every((r) => windows.some((w) => w.window_id === r.window_id && w.audio_sha256 === r.audio_sha256))) {
        assets = candidate; assets.byId = Object.fromEntries(assets.windows.map((w) => [w.window_id, w]));
      } else error("Audio map cache does not match this repair run. Timeline and coverage remain available.");
    }
    for (const [number, label] of [[windows.length, "audio windows"], [recordingIds().length, "recordings"], [data.summary.proposed_segments, "proposed intervals"], [windows.filter((w) => statusOf(w) === "audited").length, "audited windows"]]) {
      const stat = node("div", "stat"); stat.append(node("strong", "", number), node("span", "", label)); $("stats").append(stat);
    }
    for (const id of recordingIds()) { const o = node("option", "", `${recordingName(id)} / ${id}`); o.value = id; $("recordingFilter").append(o); }
    $("auditNav").href = `/repair-review?${new URLSearchParams({ run_id: state.run_id })}`;
    filtered = windows; setQueue(filtered.map((window) => ({ window })), "Audio windows");
    const initial = windows.find((w) => w.window_id === params.get("window_id")) || windows.find((w) => w.status === "has_proposals") || windows[0];
    chooseWindow(initial, { segment: initial?.segments.find(positive) }); setView(variant);
  } catch (e) { error(e.message); $("viewMeta").textContent = "Could not load dataset"; }
}
$("search").addEventListener("input", applyFilters);
for (const id of ["recordingFilter", "statusFilter"]) $(id).addEventListener("change", applyFilters);
$("resetFilters").addEventListener("click", () => { $("search").value = ""; $("recordingFilter").value = ""; $("statusFilter").value = ""; applyFilters(); });
$("clearSelection").addEventListener("click", () => { selection = null; setQueue(filtered.map((window) => ({ window })), "Audio windows"); renderView(); });
for (const button of document.querySelectorAll("[data-view]")) button.addEventListener("click", () => setView(button.dataset.view));
const cycle = (delta) => setView(views[(views.indexOf(variant) + delta + views.length) % views.length]);
$("previousView").addEventListener("click", () => cycle(-1)); $("nextView").addEventListener("click", () => cycle(1));
document.addEventListener("keydown", (event) => { if ($("labelEditor").open || ["INPUT", "TEXTAREA", "SELECT", "AUDIO", "BUTTON"].includes(document.activeElement.tagName) || document.activeElement.isContentEditable) return; if (["ArrowLeft", "ArrowRight"].includes(event.key)) { event.preventDefault(); cycle(event.key === "ArrowLeft" ? -1 : 1); } });
$("previous").addEventListener("click", () => nextWindow(-1)); $("next").addEventListener("click", () => nextWindow(1));
$("replay").addEventListener("click", () => { if (selected) chooseWindow(selected, { segment: pinnedSegment, play: true }); });
$("waveSeek").addEventListener("input", () => { if (audio.readyState) { audio.currentTime = Number($("waveSeek").value); tick(); } });
$("shabadChoice").addEventListener("change", () => updateReader(audio.currentTime, true));
$("loop").addEventListener("change", () => { if ($("loop").checked) { pinnedSegment = activeSegments(audio.currentTime)[0] || pinnedSegment; $("autoAdvance").checked = false; } });
$("autoAdvance").addEventListener("change", () => { if ($("autoAdvance").checked) $("loop").checked = false; });
audio.addEventListener("timeupdate", tick); audio.addEventListener("seeked", tick);
audio.addEventListener("ended", () => { if ($("loop").checked && selected) chooseWindow(selected, { segment: pinnedSegment, play: true }); else if ($("autoAdvance").checked) nextWindow(1, true); });
audio.addEventListener("error", () => { if (selected) error("Audio could not be loaded. The selected source file may be unavailable."); });
addEventListener("resize", drawWave);
setView(variant); icons(); load();
