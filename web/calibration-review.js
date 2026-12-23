const runSelect = document.getElementById("calibrationRunSelect");
const queueSelect = document.getElementById("calibrationQueueSelect");
const videoSelect = document.getElementById("calibrationVideoSelect");
const classificationSelect = document.getElementById("calibrationClassificationSelect");
const audio = document.getElementById("calibrationAudio");
const backButton = document.getElementById("calibrationBackButton");
const playButton = document.getElementById("calibrationPlayButton");
const forwardButton = document.getElementById("calibrationForwardButton");
const youtubeLink = document.getElementById("calibrationYoutubeLink");
const previousButton = document.getElementById("calibrationPreviousButton");
const nextButton = document.getElementById("calibrationNextButton");
const counter = document.getElementById("calibrationCounter");
const counts = document.getElementById("calibrationCounts");
const runMeta = document.getElementById("calibrationRunMeta");
const badge = document.getElementById("calibrationBadge");
const windowTime = document.getElementById("calibrationWindowTime");
const windowId = document.getElementById("calibrationWindowId");
const modelWords = document.getElementById("calibrationModelWords");
const sanitizerWords = document.getElementById("calibrationSanitizerWords");
const rawWords = document.getElementById("calibrationRawWords");
const modelWordCount = document.getElementById("calibrationModelWordCount");
const sanitizerWordCount = document.getElementById("calibrationSanitizerWordCount");
const rawWordCount = document.getElementById("calibrationRawWordCount");
const modelShabad = document.getElementById("calibrationModelShabad");
const modelCandidateMeta = document.getElementById("calibrationModelCandidateMeta");
const sanitizerShabad = document.getElementById("calibrationSanitizerShabad");
const sanitizerCandidateMeta = document.getElementById("calibrationSanitizerCandidateMeta");
const canonicalAgreement = document.getElementById("calibrationCanonicalAgreement");
const canonicalAgreementMeta = document.getElementById("calibrationCanonicalAgreementMeta");
const rawAgreement = document.getElementById("calibrationRawAgreement");
const rawAgreementMeta = document.getElementById("calibrationRawAgreementMeta");
const unresolvedShare = document.getElementById("calibrationUnresolvedShare");
const reviewTiers = document.getElementById("calibrationReviewTiers");
const modelConfidence = document.getElementById("calibrationModelConfidence");
const modelStatus = document.getElementById("calibrationModelStatus");
const status = document.getElementById("calibrationStatus");

const params = new URLSearchParams(window.location.search);
let selectedRunId = params.get("run_id") || "";
let selectedQueue = params.get("queue") || "human_review";
let selectedVideoId = params.get("video_id") || "";
let selectedClassification = params.get("classification") || "";
let requestedWindowId = params.get("window_id") || "";
let state = null;
let windows = [];
let currentIndex = 0;

runSelect.addEventListener("change", async () => {
  selectedRunId = runSelect.value;
  selectedVideoId = "";
  selectedClassification = "";
  requestedWindowId = "";
  await loadState();
});

queueSelect.addEventListener("change", async () => {
  selectedQueue = queueSelect.value;
  selectedClassification = "";
  requestedWindowId = "";
  await loadState();
});

videoSelect.addEventListener("change", async () => {
  selectedVideoId = videoSelect.value;
  selectedClassification = "";
  requestedWindowId = "";
  await loadState();
});

classificationSelect.addEventListener("change", async () => {
  selectedClassification = classificationSelect.value;
  if (selectedClassification) selectedQueue = "all";
  requestedWindowId = "";
  await loadState();
});

previousButton.addEventListener("click", () => moveWindow(-1));
nextButton.addEventListener("click", () => moveWindow(1));
backButton.addEventListener("click", () => seekRelative(-5));
forwardButton.addEventListener("click", () => seekRelative(5));
playButton.addEventListener("click", () => {
  audio.currentTime = 0;
  audio.play().catch((error) => setStatus(error.message || "Playback failed"));
});

document.addEventListener("keydown", (event) => {
  if (["INPUT", "SELECT", "TEXTAREA"].includes(document.activeElement?.tagName)) return;
  if (event.key === "ArrowLeft") moveWindow(-1);
  if (event.key === "ArrowRight") moveWindow(1);
});

loadState();

async function loadState() {
  setStatus("Loading calibration windows...");
  const url = new URL("/api/calibration-review-state", window.location.origin);
  if (selectedRunId) url.searchParams.set("run_id", selectedRunId);
  url.searchParams.set("queue", selectedQueue);
  if (selectedVideoId) url.searchParams.set("video_id", selectedVideoId);
  if (selectedClassification) url.searchParams.set("classification", selectedClassification);
  url.searchParams.set("limit", "1000");
  try {
    const response = await fetch(url);
    const payload = await response.json();
    if (!response.ok || !payload.ok) throw new Error(payload.error || "Could not load calibration review");
    state = payload;
    if (!state.available) {
      windows = [];
      render();
      setStatus("No calibration reports found");
      return;
    }
    selectedRunId = state.run.run_id;
    selectedQueue = state.selected.queue;
    selectedVideoId = state.selected.video_id;
    selectedClassification = state.selected.classification;
    windows = state.windows || [];
    currentIndex = Math.max(0, windows.findIndex((row) => row.window_id === requestedWindowId));
    if (currentIndex < 0) currentIndex = 0;
    render();
    setStatus("Ready");
  } catch (error) {
    setStatus(error.message || "Could not load calibration review");
  }
}

function render() {
  renderFilters();
  renderProgress();
  renderWindow();
  updateUrl();
}

function renderFilters() {
  replaceOptions(
    runSelect,
    (state?.runs || []).map((run) => ({
      value: run.run_id,
      label: `${run.label} (${run.eligible_window_count || run.window_count})`,
    })),
    selectedRunId,
  );
  replaceOptions(
    queueSelect,
    (state?.queues || []).map((queue) => ({
      value: queue.id,
      label: `${queue.label} (${queue.count})`,
    })),
    selectedQueue,
  );
  replaceOptions(
    videoSelect,
    [
      { value: "", label: "All videos" },
      ...(state?.videos || []).map((video) => ({
        value: video.video_id,
        label: `${video.video_id} (${video.count})`,
      })),
    ],
    selectedVideoId,
  );
  replaceOptions(
    classificationSelect,
    [
      { value: "", label: "All classifications" },
      ...(state?.classifications || []).map((classification) => ({
        value: classification.id,
        label: `${titleCase(classification.label)} (${classification.count})`,
      })),
    ],
    selectedClassification,
  );
  const summary = state?.run?.summary || {};
  runMeta.textContent = [
    `${state?.page?.eligible_total || 0} eligible windows`,
    summary.timing_padding_seconds !== undefined
      ? `${summary.timing_padding_seconds}s caption padding`
      : "",
  ].filter(Boolean).join(" · ");
}

function renderProgress() {
  const page = state?.page || {};
  counter.textContent = windows.length ? `${currentIndex + 1} / ${page.total}` : "0 / 0";
  counts.textContent = [
    `${page.total || 0} selected`,
    `${page.eligible_total || 0} eligible`,
    page.excluded_short_total ? `${page.excluded_short_total} short excluded` : "",
  ].filter(Boolean).join(" · ");
}

function renderWindow() {
  const row = currentWindow();
  previousButton.disabled = !row || currentIndex === 0;
  nextButton.disabled = !row || currentIndex >= windows.length - 1;
  backButton.disabled = !row;
  playButton.disabled = !row;
  forwardButton.disabled = !row;
  if (!row) {
    audio.removeAttribute("src");
    audio.load();
    badge.textContent = "No windows";
    badge.dataset.tone = "neutral";
    windowTime.textContent = "--:--";
    windowId.textContent = "";
    youtubeLink.hidden = true;
    setEvidence(modelWords, modelWordCount, "", 0);
    setEvidence(sanitizerWords, sanitizerWordCount, "", 0);
    setEvidence(rawWords, rawWordCount, "", 0);
    clearMetrics();
    return;
  }

  if (audio.getAttribute("src") !== row.audio_url) {
    audio.src = row.audio_url;
  }
  badge.textContent = titleCase(row.classification);
  badge.dataset.tone = classificationTone(row.classification);
  windowTime.textContent = `${formatClock(row.start_seconds)} - ${formatClock(row.end_seconds)}`;
  windowId.textContent = row.window_id;
  youtubeLink.href = row.youtube_url;
  youtubeLink.hidden = !row.youtube_url;
  setEvidence(modelWords, modelWordCount, row.model_heard_gurmukhi_words, row.model_word_count);
  setEvidence(
    sanitizerWords,
    sanitizerWordCount,
    row.canonical_sanitizer_words,
    row.canonical_sanitizer_word_count,
  );
  setEvidence(rawWords, rawWordCount, row.raw_caption_words, row.raw_caption_word_count);

  modelShabad.textContent = row.model_corpus_shabad_id || "No decisive candidate";
  modelCandidateMeta.textContent = [
    row.model_corpus_decisive ? "decisive" : "not decisive",
    row.model_corpus_vote_ratio ? `${Number(row.model_corpus_vote_ratio).toFixed(2)}x vote ratio` : "",
  ].filter(Boolean).join(" · ");
  sanitizerShabad.textContent = row.sanitizer_shabad_id || "No candidate";
  sanitizerCandidateMeta.textContent = candidateCountsText(row.sanitizer_candidate_counts);
  renderAgreement(canonicalAgreement, canonicalAgreementMeta, row.canonical_agreement, row.canonical_loose_character_agreement);
  renderAgreement(rawAgreement, rawAgreementMeta, row.raw_agreement, row.raw_loose_character_agreement);
  unresolvedShare.textContent = formatPercent(row.unresolved_share);
  reviewTiers.textContent = countMapText(row.review_tier_counts);
  modelConfidence.textContent = formatPercent(row.model_confidence);
  modelStatus.textContent = [
    row.model_ok ? "model ok" : "model failed",
    row.model_has_intelligible_voice ? "voice detected" : "no intelligible voice",
    row.model_finish_reason || "",
    row.model_error || "",
  ].filter(Boolean).join(" · ");
}

function moveWindow(delta) {
  if (!windows.length) return;
  const nextIndex = Math.max(0, Math.min(windows.length - 1, currentIndex + delta));
  if (nextIndex === currentIndex) return;
  currentIndex = nextIndex;
  requestedWindowId = currentWindow()?.window_id || "";
  renderProgress();
  renderWindow();
  updateUrl();
  window.scrollTo({ top: 0, behavior: "smooth" });
}

function seekRelative(seconds) {
  if (!currentWindow()) return;
  const duration = Number.isFinite(audio.duration) ? audio.duration : Number.POSITIVE_INFINITY;
  audio.currentTime = Math.max(0, Math.min(duration, audio.currentTime + seconds));
}

function updateUrl() {
  const url = new URL("/calibration-review", window.location.origin);
  if (selectedRunId) url.searchParams.set("run_id", selectedRunId);
  if (selectedQueue !== "human_review") url.searchParams.set("queue", selectedQueue);
  if (selectedVideoId) url.searchParams.set("video_id", selectedVideoId);
  if (selectedClassification) url.searchParams.set("classification", selectedClassification);
  if (currentWindow()?.window_id) url.searchParams.set("window_id", currentWindow().window_id);
  window.history.replaceState(null, "", `${url.pathname}${url.search}`);
}

function replaceOptions(select, options, selectedValue) {
  select.replaceChildren(...options.map((optionData) => {
    const option = document.createElement("option");
    option.value = optionData.value;
    option.textContent = optionData.label;
    return option;
  }));
  select.value = selectedValue;
}

function currentWindow() {
  return windows[currentIndex] || null;
}

function setEvidence(element, countElement, text, count) {
  element.textContent = text || "No text returned";
  element.classList.toggle("empty", !text);
  countElement.textContent = `${Number(count || 0)} words`;
}

function renderAgreement(valueElement, metaElement, agreement, looseAgreement) {
  valueElement.textContent = formatPercent(agreement?.model_coverage);
  metaElement.textContent = [
    `F1 ${formatPercent(agreement?.f1)}`,
    `source ${formatPercent(agreement?.source_coverage)}`,
    `loose chars ${formatPercent(looseAgreement?.model_coverage)}`,
  ].join(" · ");
}

function clearMetrics() {
  for (const element of [
    modelShabad,
    sanitizerShabad,
    canonicalAgreement,
    rawAgreement,
    unresolvedShare,
    modelConfidence,
  ]) element.textContent = "-";
  for (const element of [
    modelCandidateMeta,
    sanitizerCandidateMeta,
    canonicalAgreementMeta,
    rawAgreementMeta,
    reviewTiers,
    modelStatus,
  ]) element.textContent = "";
}

function candidateCountsText(value) {
  return Object.entries(value || {})
    .sort((left, right) => Number(right[1]) - Number(left[1]))
    .slice(0, 3)
    .map(([candidate, count]) => `${candidate}: ${count}`)
    .join(" · ");
}

function countMapText(value) {
  return Object.entries(value || {})
    .map(([key, count]) => `${titleCase(key)}: ${count}`)
    .join(" · ");
}

function classificationTone(classification) {
  if (["candidate_conflict", "sanitizer_underperforms_raw"].includes(classification)) return "error";
  if (classification === "sanitizer_abstains") return "abstain";
  if (["partial_agreement", "low_agreement"].includes(classification)) return "uncertain";
  if (["model_failure", "model_text_too_short", "no_intelligible_voice"].includes(classification)) return "retry";
  if (classification === "sanitizer_agrees") return "confirmed";
  return "neutral";
}

function titleCase(value) {
  return String(value || "")
    .replaceAll("_", " ")
    .replace(/\b\w/g, (character) => character.toUpperCase());
}

function formatPercent(value) {
  const number = Number(value);
  return Number.isFinite(number) ? `${Math.round(number * 100)}%` : "-";
}

function formatClock(value) {
  const seconds = Math.max(0, Number(value || 0));
  const hours = Math.floor(seconds / 3600);
  const minutes = Math.floor((seconds % 3600) / 60);
  const remaining = Math.floor(seconds % 60);
  return hours
    ? `${hours}:${String(minutes).padStart(2, "0")}:${String(remaining).padStart(2, "0")}`
    : `${String(minutes).padStart(2, "0")}:${String(remaining).padStart(2, "0")}`;
}

function setStatus(message) {
  status.textContent = message;
}
