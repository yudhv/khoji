const labelAudio = document.getElementById("labelAudio");
const mediaFile = document.getElementById("mediaFile");
const recordingSelect = document.getElementById("recordingSelect");
const labelerTitle = document.getElementById("labelerTitle");
const labelerMeta = document.getElementById("labelerMeta");
const currentTime = document.getElementById("currentTime");
const durationTime = document.getElementById("durationTime");
const activeLabel = document.getElementById("activeLabel");
const rewindButton = document.getElementById("rewindButton");
const playPauseButton = document.getElementById("playPauseButton");
const forwardButton = document.getElementById("forwardButton");
const scrubber = document.getElementById("scrubber");
const finishButton = document.getElementById("finishButton");
const resetButton = document.getElementById("resetButton");
const previousShabadButton = document.getElementById("previousShabadButton");
const nextShabadButton = document.getElementById("nextShabadButton");
const shabadNavLabel = document.getElementById("shabadNavLabel");
const lineSearch = document.getElementById("lineSearch");
const lineList = document.getElementById("lineList");
const segmentList = document.getElementById("segmentList");
const labelStatus = document.getElementById("labelStatus");
const stateButtons = Array.from(document.querySelectorAll("[data-state]"));

const params = new URLSearchParams(window.location.search);
let recordingId = params.get("recording_id") || "";
let selectedShabadId = params.get("shabad_id") || "";
let state = null;
let query = "";
let searchResults = [];
let searchLoading = false;
let searchTimer = null;
let selectedState = "line";
let selectedLineId = "";
let keyboardLabelInFlight = false;
let activePlaybackSegmentKey = "";

stateButtons.forEach((button) => {
  button.addEventListener("click", () => {
    selectedState = button.dataset.state || "line";
    renderStateButtons();
    renderLines();
    setStatus("Ready");
  });
});

lineSearch.addEventListener("input", () => {
  query = lineSearch.value.trim();
  if (!query) {
    searchResults = [];
    searchLoading = false;
    renderLines();
    setStatus("Ready");
    return;
  }
  if (compactQueryLength(query) < 3) {
    searchResults = [];
    searchLoading = false;
    renderLines();
    setStatus("Type at least 3 characters");
    return;
  }
  searchLoading = true;
  renderLines();
  setStatus("Searching SGGS...");
  window.clearTimeout(searchTimer);
  searchTimer = window.setTimeout(searchCanonicalLines, 220);
});

mediaFile.addEventListener("change", async () => {
  const file = mediaFile.files?.[0];
  if (!file) return;
  await uploadRecording(file);
});

recordingSelect.addEventListener("change", async () => {
  const nextRecordingId = recordingSelect.value;
  if (!nextRecordingId || nextRecordingId === recordingId) return;
  await loadRecording(nextRecordingId);
});

labelAudio.addEventListener("timeupdate", () => {
  updatePlaybackPosition();
});

labelAudio.addEventListener("loadedmetadata", () => {
  syncScrubberBounds();
  updatePlaybackPosition();
});

labelAudio.addEventListener("durationchange", () => {
  syncScrubberBounds();
  updatePlaybackPosition();
});

labelAudio.addEventListener("play", renderPlaybackState);
labelAudio.addEventListener("pause", renderPlaybackState);
labelAudio.addEventListener("ended", renderPlaybackState);

rewindButton.addEventListener("click", () => {
  seekRelative(-5);
});

forwardButton.addEventListener("click", () => {
  seekRelative(5);
});

playPauseButton.addEventListener("click", async () => {
  if (labelAudio.paused || labelAudio.ended) {
    try {
      await labelAudio.play();
    } catch (error) {
      setStatus(error.message || "Could not play media");
    }
    return;
  }
  labelAudio.pause();
});

scrubber.addEventListener("input", () => {
  seekTo(Number(scrubber.value));
});

finishButton.addEventListener("click", async () => {
  await postLabel("/api/label-finish", { time_s: labelAudio.currentTime || 0 });
});

resetButton.addEventListener("click", async () => {
  if (!window.confirm("Reset labels for this recording?")) return;
  await postLabel("/api/label-reset", { shabad_id: currentShabadId() });
});

previousShabadButton.addEventListener("click", async () => {
  const shabad = state?.shabad_navigation?.previous;
  if (shabad?.shabad_id) {
    await loadShabad(shabad.shabad_id);
  }
});

nextShabadButton.addEventListener("click", async () => {
  const shabad = state?.shabad_navigation?.next;
  if (shabad?.shabad_id) {
    await loadShabad(shabad.shabad_id);
  }
});

document.addEventListener("keydown", async (event) => {
  if (event.key !== "ArrowRight" && event.key !== "ArrowLeft") return;
  if (event.altKey || event.ctrlKey || event.metaKey || shouldIgnoreShortcutTarget(event.target)) {
    return;
  }
  event.preventDefault();
  await moveLineLabel(event.key === "ArrowRight" ? 1 : -1);
});

loadState();

async function loadState() {
  setStatus("Loading...");
  const response = await fetch(labelerStateUrl());
  const payload = await response.json();
  if (!response.ok || payload.error) {
    throw new Error(payload.error || "Could not load labeler");
  }
  applyState(payload);
  labelAudio.src = state.recording.audio_url;
  labelAudio.load();
  updateUrl();
  render();
  syncScrubberBounds();
  updatePlaybackPosition(0);
  setStatus("Ready");
}

async function loadRecording(nextRecordingId) {
  labelAudio.pause();
  recordingId = nextRecordingId;
  selectedShabadId = "";
  selectedLineId = "";
  activePlaybackSegmentKey = "";
  query = "";
  searchResults = [];
  searchLoading = false;
  lineSearch.value = "";
  setStatus("Loading sample...");
  const response = await fetch(labelerStateUrl());
  const payload = await response.json();
  if (!response.ok || payload.error) {
    setStatus(payload.error || "Could not load sample");
    return false;
  }
  applyState(payload);
  labelAudio.src = state.recording.audio_url;
  labelAudio.load();
  updateUrl();
  render();
  syncScrubberBounds();
  updatePlaybackPosition(0);
  setStatus("Ready");
  return true;
}

async function loadShabad(shabadId) {
  selectedShabadId = shabadId;
  selectedLineId = "";
  query = "";
  searchResults = [];
  searchLoading = false;
  lineSearch.value = "";
  setStatus("Loading shabad...");
  const response = await fetch(labelerStateUrl());
  const payload = await response.json();
  if (!response.ok || payload.error) {
    setStatus(payload.error || "Could not load shabad");
    return false;
  }
  applyState(payload);
  updateUrl();
  render();
  setStatus("Ready");
  return true;
}

function labelerStateUrl() {
  const url = new URL("/api/labeler-state", window.location.origin);
  url.searchParams.set("recording_id", recordingId);
  if (selectedShabadId) {
    url.searchParams.set("shabad_id", selectedShabadId);
  }
  return url;
}

function applyState(payload) {
  state = payload;
  recordingId = state.recording.recording_id;
  selectedShabadId = state.shabad?.shabad_id || selectedShabadId;
  labelerTitle.textContent = state.shabad?.title || "Search SGGS to choose a line";
  labelerMeta.textContent = [
    state.shabad?.raag,
    state.shabad?.author,
    state.shabad?.ang ? `Ang ${state.shabad.ang}` : "",
    state.recording.recording_id,
  ].filter(Boolean).join(" · ");
}

function updateUrl() {
  const url = new URL("/labeler", window.location.origin);
  url.searchParams.set("recording_id", recordingId);
  if (selectedShabadId) {
    url.searchParams.set("shabad_id", selectedShabadId);
  }
  window.history.replaceState(null, "", `${url.pathname}${url.search}`);
}

function render() {
  renderRecordingPicker();
  renderStateButtons();
  renderShabadNavigation();
  renderLines();
  renderSegments();
}

function renderRecordingPicker() {
  const recordings = state?.recordings || [];
  if (!recordings.length) {
    const option = document.createElement("option");
    option.value = "";
    option.textContent = "No samples found";
    recordingSelect.replaceChildren(option);
    recordingSelect.disabled = true;
    return;
  }
  const currentValue = recordingSelect.value;
  recordingSelect.replaceChildren(...recordings.map((recording) => {
    const option = document.createElement("option");
    option.value = recording.recording_id;
    option.textContent = recordingOptionLabel(recording);
    return option;
  }));
  recordingSelect.value = recordings.some((recording) => recording.recording_id === recordingId)
    ? recordingId
    : currentValue;
  recordingSelect.disabled = false;
}

function recordingOptionLabel(recording) {
  const title = recording.clip_id || recording.recording_id;
  const shabad = recording.shabad_title || recording.raag || "Unmatched shabad";
  const duration = recording.duration_ms ? formatClock(recording.duration_ms / 1000) : "";
  const raw = recording.raw_text ? ` · ${truncate(recording.raw_text, 42)}` : "";
  return [title, shabad, duration].filter(Boolean).join(" · ") + raw;
}

function truncate(value, maxLength) {
  const text = String(value || "");
  return text.length > maxLength ? `${text.slice(0, maxLength - 1)}…` : text;
}

function renderStateButtons() {
  stateButtons.forEach((button) => {
    button.classList.toggle("active", button.dataset.state === selectedState);
  });
}

function renderShabadNavigation() {
  const navigation = state?.shabad_navigation || {};
  const total = navigation.total || 0;
  const current = navigation.current_index;
  previousShabadButton.disabled = !navigation.previous;
  nextShabadButton.disabled = !navigation.next;
  shabadNavLabel.textContent = current === null || current === undefined
    ? "No shabad selected"
    : `${current + 1} / ${total}`;
  previousShabadButton.title = navigation.previous?.title || "No previous shabad";
  nextShabadButton.title = navigation.next?.title || "No next shabad";
}

function renderLines() {
  if (!state) return;
  const activeLineId = currentVisibleSegment()?.line_id || "";
  const usingSearch = Boolean(query);
  const lines = usingSearch ? searchResults : (state.shabad?.lines || []);

  if (usingSearch && compactQueryLength(query) < 3) {
    const hint = document.createElement("p");
    hint.className = "segment-empty";
    hint.textContent = "Type at least 3 characters";
    lineList.replaceChildren(hint);
    return;
  }

  if (usingSearch && searchLoading) {
    const loading = document.createElement("p");
    loading.className = "segment-empty";
    loading.textContent = "Searching SGGS...";
    lineList.replaceChildren(loading);
    return;
  }

  if (usingSearch && lines.length === 0) {
    const empty = document.createElement("p");
    empty.className = "segment-empty";
    empty.textContent = "No matching lines";
    lineList.replaceChildren(empty);
    return;
  }

  if (!usingSearch && lines.length === 0) {
    const empty = document.createElement("p");
    empty.className = "segment-empty";
    empty.textContent = "Search SGGS to choose the first line";
    lineList.replaceChildren(empty);
    return;
  }

  lineList.replaceChildren(...lines.map((line) => {
    const card = document.createElement("div");
    card.dataset.lineId = line.line_id;
    card.className = [
      "label-line",
      line.line_id === activeLineId ? "active" : "",
      line.line_id === selectedLineId ? "cursor" : "",
    ].filter(Boolean).join(" ");

    const button = document.createElement("button");
    button.type = "button";
    button.className = "label-line-main";
    button.addEventListener("click", () => startLine(line));

    const order = document.createElement("div");
    order.className = "label-line-order";
    order.textContent = `${line.order}`;

    const text = document.createElement("div");
    text.className = "label-line-text";
    text.textContent = line.text;

    const subtext = document.createElement("div");
    subtext.className = "label-line-subtext";
    subtext.textContent = usingSearch
      ? [
          line.shabad_title,
          line.ang ? `Ang ${line.ang}` : "",
          line.punjabi_translation || line.english_translation || line.section,
        ].filter(Boolean).join(" · ")
      : line.punjabi_translation || line.english_translation || line.section;

    button.append(order, text, subtext);
    card.append(button);

    return card;
  }));
}

function compactQueryLength(value) {
  return value.replace(/\s+/g, "").length;
}

async function searchCanonicalLines() {
  const currentQuery = query;
  if (!currentQuery) return;
  try {
    const response = await fetch(`/api/search-lines?q=${encodeURIComponent(currentQuery)}&top_k=30`);
    const payload = await response.json();
    if (!response.ok || payload.error) {
      throw new Error(payload.error || "Search failed");
    }
    if (currentQuery !== query) return;
    searchResults = payload.results || [];
    searchLoading = false;
    renderLines();
    setStatus("Ready");
  } catch (error) {
    if (currentQuery !== query) return;
    searchResults = [];
    searchLoading = false;
    renderLines();
    setStatus(error.message);
  }
}

async function startLine(line) {
  const wasSearching = Boolean(query);
  selectedShabadId = line.shabad_id || state?.shabad?.shabad_id || selectedShabadId;
  selectedLineId = line.line_id;
  const payload = {
    line_id: line.line_id,
    time_s: labelAudio.currentTime || 0,
    state: selectedState,
  };
  const saved = await postLabel("/api/label-line-click", {
    ...payload,
  });
  if (saved && wasSearching) {
    query = "";
    searchResults = [];
    searchLoading = false;
    lineSearch.value = "";
    updateUrl();
    renderLines();
  }
}

async function postLabel(path, payload) {
  setStatus("Saving...");
  const response = await fetch(path, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ recording_id: recordingId, ...payload }),
  });
  const result = await response.json();
  if (!response.ok || result.error) {
    setStatus(result.error || "Save failed");
    return false;
  }
  applyState(result);
  updateUrl();
  render();
  setStatus("Saved");
  return true;
}

async function uploadRecording(file) {
  setStatus("Uploading...");
  const form = new FormData();
  form.append("audio", file, file.name);
  const response = await fetch("/api/recording-upload", {
    method: "POST",
    body: form,
  });
  const result = await response.json();
  if (!response.ok || result.error) {
    setStatus(result.error || "Upload failed");
    return;
  }
  state = result;
  recordingId = state.recording.recording_id;
  selectedShabadId = state.shabad?.shabad_id || "";
  selectedLineId = "";
  query = "";
  searchResults = [];
  searchLoading = false;
  lineSearch.value = "";
  labelAudio.src = state.recording.audio_url;
  labelAudio.load();
  applyState(result);
  updateUrl();
  render();
  syncScrubberBounds();
  updatePlaybackPosition(0);
  setStatus("Ready");
}

function renderSegments() {
  if (!state) return;
  const labels = state.labels || [];
  const active = currentVisibleSegment();
  activeLabel.textContent = active
    ? `Active: ${labelSummary(active)}`
    : "No active segment at current time";

  if (labels.length === 0) {
    const empty = document.createElement("p");
    empty.className = "segment-empty";
    empty.textContent = "No segments yet";
    segmentList.replaceChildren(empty);
    return;
  }

  segmentList.replaceChildren(...labels.map((label, index) => {
    const item = document.createElement("div");
    item.className = [
      "segment-item",
      label.end_s ? "" : "open",
      label === active ? "active" : "",
    ].filter(Boolean).join(" ");
    item.addEventListener("click", () => {
      seekTo(Number(label.start_s || 0));
      selectedLineId = label.line_id || "";
      syncPlaybackReview({ force: true, scroll: true });
    });

    const time = document.createElement("div");
    time.className = "segment-time";
    time.textContent = `${label.start_s || "?"} -> ${label.end_s || "open"}`;

    const text = document.createElement("div");
    text.className = "segment-text";
    text.textContent = `${index + 1}. ${labelSummary(label)}`;

    item.append(time, text);
    return item;
  }));
}

function labelSummary(label) {
  const stateText = stateLabel(label.state || "line");
  const range = label.word_start_index !== "" && label.word_end_index !== ""
    ? ` [${label.word_start_index}:${label.word_end_index}]`
    : "";
  return `${stateText}: ${label.text || label.segment_type}${range}`;
}

function stateLabel(value) {
  return String(value || "line").replace("_", " ");
}

function currentOpenSegment() {
  const labels = state?.labels || [];
  const last = labels[labels.length - 1];
  return last && !last.end_s ? last : null;
}

function currentVisibleSegment() {
  return currentOpenSegment() || segmentAtTime(labelAudio.currentTime || 0);
}

function segmentAtTime(seconds) {
  const labels = state?.labels || [];
  const numericTime = Number(seconds || 0);
  return labels.find((label) => {
    const start = Number(label.start_s || 0);
    const end = label.end_s === "" ? Number.POSITIVE_INFINITY : Number(label.end_s || 0);
    return numericTime >= start && numericTime < end;
  }) || null;
}

function segmentKey(segment) {
  if (!segment) return "";
  return [
    segment.segment_id,
    segment.line_id,
    segment.start_s,
    segment.end_s,
    segment.state,
  ].join("|");
}

function currentShabadId() {
  return state?.shabad?.shabad_id || selectedShabadId;
}

async function moveLineLabel(direction) {
  if (keyboardLabelInFlight) return;
  keyboardLabelInFlight = true;
  try {
    await moveLineLabelOnce(direction);
  } finally {
    keyboardLabelInFlight = false;
  }
}

async function moveLineLabelOnce(direction) {
  const lines = state?.shabad?.lines || [];
  if (!lines.length) return;
  const currentIndex = currentLineIndex(lines);
  if (currentIndex < 0) {
    const fallback = direction > 0 ? firstLine(lines) : lastLine(lines);
    if (fallback) await startLine(fallback);
    return;
  }

  const nextIndex = currentIndex + direction;
  if (nextIndex >= 0 && nextIndex < lines.length) {
    await startLine(lines[nextIndex]);
    return;
  }

  await loadNeighborShabadAndLabel(direction > 0 ? "next" : "previous");
}

async function loadNeighborShabadAndLabel(direction) {
  const shabad = state?.shabad_navigation?.[direction];
  if (!shabad?.shabad_id) return;
  const loaded = await loadShabad(shabad.shabad_id);
  if (!loaded) return;
  const lines = state?.shabad?.lines || [];
  const boundary = direction === "next" ? firstLine(lines) : lastLine(lines);
  if (boundary) await startLine(boundary);
}

function currentLineIndex(lines) {
  const lineId = selectedLineId || currentOpenSegment()?.line_id || "";
  return lines.findIndex((line) => line.line_id === lineId);
}

function firstLine(lines) {
  return lines[0] || null;
}

function lastLine(lines) {
  return lines[lines.length - 1] || null;
}

function shouldIgnoreShortcutTarget(target) {
  if (!(target instanceof Element)) return false;
  return Boolean(target.closest("input, textarea, select, [contenteditable='true']"));
}

function setStatus(text) {
  labelStatus.textContent = text;
}

function seekRelative(deltaSeconds) {
  seekTo((labelAudio.currentTime || 0) + deltaSeconds);
}

function seekTo(seconds) {
  const duration = knownDuration();
  const nextTime = clamp(seconds, 0, duration || Number.MAX_SAFE_INTEGER);
  try {
    labelAudio.currentTime = nextTime;
    updatePlaybackPosition(nextTime);
  } catch (error) {
    setStatus("Could not seek in this media");
  }
}

function syncScrubberBounds() {
  const duration = knownDuration();
  scrubber.max = String(duration || 0);
  durationTime.textContent = duration ? formatClock(duration) : "--:--.---";
  const hasMedia = Boolean(labelAudio.currentSrc || labelAudio.src);
  const canSeek = hasMedia && duration > 0;
  scrubber.disabled = !canSeek;
  rewindButton.disabled = !canSeek;
  forwardButton.disabled = !canSeek;
  playPauseButton.disabled = !hasMedia;
  renderPlaybackState();
}

function updatePlaybackPosition(seconds = labelAudio.currentTime || 0) {
  currentTime.textContent = formatClock(seconds);
  const duration = knownDuration();
  if (duration) {
    scrubber.value = String(clamp(seconds, 0, duration));
  }
  syncPlaybackReview();
}

function renderPlaybackState() {
  playPauseButton.textContent = labelAudio.paused || labelAudio.ended ? "Play" : "Pause";
}

function syncPlaybackReview({ force = false, scroll = false } = {}) {
  const active = currentVisibleSegment();
  const nextKey = segmentKey(active);
  if (!force && nextKey === activePlaybackSegmentKey) return;
  activePlaybackSegmentKey = nextKey;
  if (active?.line_id) {
    selectedLineId = active.line_id;
  }
  renderLines();
  renderSegments();
  if (scroll || (!labelAudio.paused && active?.line_id)) {
    scrollActiveLineIntoView(active.line_id);
  }
}

function scrollActiveLineIntoView(lineId) {
  if (!lineId || query) return;
  const selector = `.label-line[data-line-id="${cssEscape(lineId)}"]`;
  const element = lineList.querySelector(selector);
  if (element) {
    element.scrollIntoView({ block: "center", behavior: labelAudio.paused ? "auto" : "smooth" });
  }
}

function cssEscape(value) {
  if (window.CSS?.escape) return window.CSS.escape(value);
  return String(value).replace(/["\\]/g, "\\$&");
}

function knownDuration() {
  if (Number.isFinite(labelAudio.duration) && labelAudio.duration > 0) {
    return labelAudio.duration;
  }
  const manifestDurationMs = Number(state?.recording?.duration_ms || 0);
  return manifestDurationMs > 0 ? manifestDurationMs / 1000 : 0;
}

function clamp(value, min, max) {
  return Math.min(Math.max(value, min), max);
}

function formatClock(seconds) {
  const minutes = Math.floor(seconds / 60);
  const wholeSeconds = Math.floor(seconds % 60);
  const millis = Math.floor((seconds % 1) * 1000);
  return `${String(minutes).padStart(2, "0")}:${String(wholeSeconds).padStart(2, "0")}.${String(millis).padStart(3, "0")}`;
}
