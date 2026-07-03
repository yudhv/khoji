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
const captionTeacherPanel = document.getElementById("captionTeacherPanel");
const captionTeacherMeta = document.getElementById("captionTeacherMeta");
const captionTeacherRaw = document.getElementById("captionTeacherRaw");
const captionTeacherSanitized = document.getElementById("captionTeacherSanitized");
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
let activeTeacherProposalKey = "";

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
  activeTeacherProposalKey = "";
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
  selectedShabadId = state.shabad?.shabad_id || state.caption_teacher?.dominant_shabad_id || selectedShabadId;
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
  renderCaptionTeacher();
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
  const title = recording.clip_id || recording.video_id || recording.recording_id;
  const source = sourceLabel(recording);
  const shabad = recording.shabad_title || recording.raag || "Unmatched shabad";
  const duration = recording.duration_ms ? formatClock(recording.duration_ms / 1000) : "";
  const teacher = recording.has_caption_teacher ? " · caption teacher" : "";
  const raw = recording.raw_text ? ` · ${truncate(recording.raw_text, 42)}` : "";
  return [source, title, shabad, duration].filter(Boolean).join(" · ") + teacher + raw;
}

function sourceLabel(recording) {
  if (recording.source_collection === "sgpc_harmandir_sahib") return "SGPC";
  if (recording.source_collection) return recording.source_collection;
  return "";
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
  const teacherProposal = currentCaptionProposal();
  const activeLineId = currentVisibleSegment()?.line_id || teacherProposal?.candidate_line_id || "";
  const selectedRange = selectedWordRange();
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
    const teacherRange = teacherWordRangeForLine(teacherProposal, line.line_id);
    card.className = [
      "label-line",
      line.line_id === activeLineId ? "active" : "",
      line.line_id === selectedLineId ? "cursor" : "",
      teacherRange ? "teacher-word-line" : "",
    ].filter(Boolean).join(" ");

    const main = document.createElement("div");
    main.className = "label-line-main";

    const order = document.createElement("button");
    order.type = "button";
    order.className = "label-line-order";
    order.textContent = `${line.order}`;
    order.addEventListener("click", () => startLine(line));

    const words = document.createElement("div");
    words.className = "label-word-strip";
    words.append(...lineWordButtons(line, teacherRange, selectedRange));

    const subtext = document.createElement("div");
    subtext.className = "label-line-subtext";
    subtext.textContent = usingSearch
      ? [
          line.shabad_title,
          line.ang ? `Ang ${line.ang}` : "",
          line.punjabi_translation || line.english_translation || line.section,
        ].filter(Boolean).join(" · ")
      : line.punjabi_translation || line.english_translation || line.section;

    main.append(order, words, subtext);
    card.append(main);

    return card;
  }));
}

function lineWordButtons(line, teacherRange, selectedRange) {
  const words = Array.isArray(line.word_units) && line.word_units.length
    ? line.word_units
    : String(line.text || "").split(/\s+/).filter(Boolean);
  if (!words.length) {
    const button = document.createElement("button");
    button.type = "button";
    button.className = "label-word whole-line";
    button.textContent = line.text || "Untitled line";
    button.addEventListener("click", () => startLine(line));
    return [button];
  }
  return words.map((word, index) => {
    const button = document.createElement("button");
    button.type = "button";
    button.className = [
      "label-word",
      teacherRange && index >= teacherRange.start && index < teacherRange.end ? "teacher-current" : "",
      selectedRange?.line_id === line.line_id
        && index >= selectedRange.start
        && index < selectedRange.end ? "selected" : "",
    ].filter(Boolean).join(" ");
    button.textContent = word;
    button.addEventListener("click", () => selectWord(line, index));
    return button;
  });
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

async function selectWord(line, wordIndex) {
  const wasSearching = Boolean(query);
  selectedShabadId = line.shabad_id || state?.shabad?.shabad_id || selectedShabadId;
  selectedLineId = line.line_id;
  const saved = await postLabel("/api/label-line-click", {
    line_id: line.line_id,
    time_s: labelAudio.currentTime || 0,
    state: selectedState,
    word_start_index: wordIndex,
    word_end_index: wordIndex + 1,
    phrase_note: "caption_teacher_review",
    replace_active: true,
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

function renderCaptionTeacher() {
  const teacher = state?.caption_teacher;
  if (!captionTeacherPanel) return;
  if (!teacher?.available) {
    captionTeacherPanel.hidden = true;
    captionTeacherRaw.replaceChildren();
    captionTeacherSanitized.replaceChildren();
    return;
  }

  captionTeacherPanel.hidden = false;
  const tokenCount = teacher.tokens?.length || 0;
  const proposalCount = teacher.proposals?.length || 0;
  const dominant = teacher.dominant_shabad_id ? `shabad ${teacher.dominant_shabad_id}` : "";
  captionTeacherMeta.textContent = [
    teacher.video_id,
    dominant,
    tokenCount ? `${tokenCount} tokens` : "",
    proposalCount ? `${proposalCount} proposals` : "",
  ].filter(Boolean).join(" · ");

  const tokens = captionTokensNearCurrentTime(teacher.tokens || []);
  captionTeacherRaw.replaceChildren(
    ...(tokens.length ? tokens.map(captionTokenElement) : [captionEmpty("No caption tokens here")])
  );

  const proposal = currentCaptionProposal();
  captionTeacherSanitized.replaceChildren(
    proposal ? captionProposalElement(proposal) : captionEmpty("No canonical word here")
  );
}

function captionTokensNearCurrentTime(tokens) {
  const nowMs = (labelAudio.currentTime || 0) * 1000;
  return tokens
    .filter((token) => Number(token.end_ms || 0) >= nowMs - 1500 && Number(token.start_ms || 0) <= nowMs + 3500)
    .sort((left, right) => Number(left.start_ms || 0) - Number(right.start_ms || 0))
    .slice(0, 18);
}

function currentCaptionProposal() {
  const proposals = state?.caption_teacher?.proposals || [];
  if (!proposals.length) return null;
  const nowMs = (labelAudio.currentTime || 0) * 1000;
  const currentShabad = currentShabadId();
  const reviewable = proposals
    .filter(isCaptionProposalReviewable)
    .filter((proposal) => !currentShabad || !proposal.candidate_shabad_id || proposal.candidate_shabad_id === currentShabad);
  const active = reviewable
    .filter((proposal) => Number(proposal.token_start_ms || 0) <= nowMs && Number(proposal.token_end_ms || 0) > nowMs)
    .sort((left, right) => {
      const start = Number(right.token_start_ms || 0) - Number(left.token_start_ms || 0);
      if (start !== 0) return start;
      const status = statusRank(left.status) - statusRank(right.status);
      if (status !== 0) return status;
      const confidence = Number(right.confidence || 0) - Number(left.confidence || 0);
      if (confidence !== 0) return confidence;
      return Number(left.token_start_ms || 0) - Number(right.token_start_ms || 0);
    });
  if (active.length) return active[0];
  return reviewable
    .filter((proposal) => {
      const start = Number(proposal.token_start_ms || 0);
      const end = Number(proposal.token_end_ms || 0);
      return end >= nowMs - 700 && start <= nowMs + 700;
    })
    .sort((left, right) => (
      Math.abs(Number(left.token_start_ms || 0) - nowMs)
      - Math.abs(Number(right.token_start_ms || 0) - nowMs)
    ))[0] || null;
}

function statusRank(status) {
  if (status === "exact" || status === "matched") return 0;
  if (status === "orthographic_variant") return 1;
  if (status === "sequence_safe" || status === "corrected") return 2;
  if (status === "contextual_guess") return 3;
  if (status === "unresolved") return 5;
  return 4;
}

function isCaptionProposalTrainingSafe(proposal) {
  return proposal.training_candidate === true
    || ["exact", "orthographic_variant", "sequence_safe"].includes(proposal.status);
}

function isCaptionProposalReviewable(proposal) {
  return isCaptionProposalTrainingSafe(proposal)
    || ["contextual_guess", "matched", "corrected"].includes(proposal.status);
}

function captionTokenElement(token) {
  const item = document.createElement("button");
  item.type = "button";
  item.className = [
    "caption-teacher-item",
    isMsActive(token.start_ms, token.end_ms) ? "active" : "",
  ].filter(Boolean).join(" ");
  item.addEventListener("click", () => seekTo(Number(token.start_ms || 0) / 1000));

  const time = document.createElement("div");
  time.className = "caption-teacher-time";
  time.textContent = msRange(token.start_ms, token.end_ms);

  const text = document.createElement("div");
  text.className = "caption-teacher-text";
  text.textContent = token.token_text || token.normalized_text || "";

  const meta = document.createElement("div");
  meta.className = "caption-teacher-subtext";
  meta.textContent = [token.language, token.normalized_text].filter(Boolean).join(" · ");

  item.append(time, text, meta);
  return item;
}

function captionProposalElement(proposal) {
  const item = document.createElement("button");
  item.type = "button";
  const reviewable = isCaptionProposalReviewable(proposal);
  const tier = proposal.review_tier || (isCaptionProposalTrainingSafe(proposal) ? "training_safe" : "review_only");
  item.className = [
    "caption-teacher-item",
    reviewable ? proposal.status : "unresolved",
    reviewable ? tier : "",
    isMsActive(proposal.token_start_ms, proposal.token_end_ms) ? "active" : "",
  ].filter(Boolean).join(" ");
  item.addEventListener("click", async () => {
    seekTo(Number(proposal.token_start_ms || 0) / 1000);
    if (proposal.candidate_shabad_id && proposal.candidate_shabad_id !== currentShabadId()) {
      await loadShabad(proposal.candidate_shabad_id);
    }
    if (proposal.candidate_line_id) {
      selectedLineId = proposal.candidate_line_id;
      renderLines();
      scrollActiveLineIntoView(proposal.candidate_line_id);
    }
  });

  const time = document.createElement("div");
  time.className = "caption-teacher-time";
  time.textContent = msRange(proposal.token_start_ms, proposal.token_end_ms);

  const text = document.createElement("div");
  text.className = "caption-teacher-text";
  text.textContent = reviewable
    ? wordsText(proposal.canonical_words)
    : wordsText(proposal.raw_caption_words);

  const meta = document.createElement("div");
  meta.className = "caption-teacher-subtext";
  const location = proposal.candidate_line_id
    ? `${proposal.candidate_line_id} · words ${proposal.word_start_index}:${proposal.word_end_index}`
    : "unresolved";
  meta.textContent = [
    location,
    reviewable ? proposal.status : "",
    reviewable ? tier.replace("_", " ") : "",
    reviewable ? formatConfidence(proposal.confidence) : "",
    wordsText(proposal.raw_caption_words),
  ].filter(Boolean).join(" · ");

  item.append(time, text, meta);
  return item;
}

function teacherWordRangeForLine(proposal, lineId) {
  if (!proposal || proposal.candidate_line_id !== lineId) return null;
  const start = Number(proposal.word_start_index);
  const end = Number(proposal.word_end_index);
  if (!Number.isInteger(start) || !Number.isInteger(end) || end <= start) return null;
  return { start, end };
}

function selectedWordRange() {
  const segment = currentVisibleSegment();
  if (!segment || segment.word_start_index === "" || segment.word_end_index === "") return null;
  const start = Number(segment.word_start_index);
  const end = Number(segment.word_end_index);
  if (!Number.isInteger(start) || !Number.isInteger(end) || end <= start) return null;
  return { line_id: segment.line_id, start, end };
}

function captionEmpty(text) {
  const empty = document.createElement("p");
  empty.className = "segment-empty";
  empty.textContent = text;
  return empty;
}

function wordsText(words) {
  return Array.isArray(words) ? words.filter(Boolean).join(" ") : "";
}

function formatConfidence(value) {
  return `${Math.round(Number(value || 0) * 100)}%`;
}

function isMsActive(startMs, endMs) {
  const nowMs = (labelAudio.currentTime || 0) * 1000;
  return nowMs >= Number(startMs || 0) && nowMs < Number(endMs || 0);
}

function msRange(startMs, endMs) {
  return `${formatClock(Number(startMs || 0) / 1000)} -> ${formatClock(Number(endMs || 0) / 1000)}`;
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
    segment.word_start_index,
    segment.word_end_index,
  ].join("|");
}

function proposalKey(proposal) {
  if (!proposal) return "";
  return [
    proposal.proposal_id,
    proposal.candidate_line_id,
    proposal.word_start_index,
    proposal.word_end_index,
    proposal.token_start_ms,
    proposal.token_end_ms,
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
  renderCaptionTeacher();
}

function renderPlaybackState() {
  playPauseButton.textContent = labelAudio.paused || labelAudio.ended ? "Play" : "Pause";
}

function syncPlaybackReview({ force = false, scroll = false } = {}) {
  const active = currentVisibleSegment();
  const teacherProposal = currentCaptionProposal();
  const nextKey = segmentKey(active);
  const nextTeacherKey = proposalKey(teacherProposal);
  if (!force && nextKey === activePlaybackSegmentKey && nextTeacherKey === activeTeacherProposalKey) return;
  activePlaybackSegmentKey = nextKey;
  activeTeacherProposalKey = nextTeacherKey;
  if (active?.line_id) {
    selectedLineId = active.line_id;
  } else if (teacherProposal?.candidate_line_id) {
    selectedLineId = teacherProposal.candidate_line_id;
  }
  renderLines();
  renderSegments();
  const lineId = active?.line_id || teacherProposal?.candidate_line_id || "";
  if (scroll || (!labelAudio.paused && lineId)) {
    scrollActiveLineIntoView(lineId);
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
