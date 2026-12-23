const mobileReviewAudio = document.getElementById("mobileReviewAudio");
const mobileRecordingSelect = document.getElementById("mobileRecordingSelect");
const mobileReviewMode = document.getElementById("mobileReviewMode");
const mobileReviewTitle = document.getElementById("mobileReviewTitle");
const mobileReviewMeta = document.getElementById("mobileReviewMeta");
const mobileBackButton = document.getElementById("mobileBackButton");
const mobileForwardButton = document.getElementById("mobileForwardButton");
const mobilePlayClipButton = document.getElementById("mobilePlayClipButton");
const mobileLoopButton = document.getElementById("mobileLoopButton");
const mobileProposalCounter = document.getElementById("mobileProposalCounter");
const mobileReviewCounts = document.getElementById("mobileReviewCounts");
const mobilePreviousProposalButton = document.getElementById("mobilePreviousProposalButton");
const mobileNextProposalButton = document.getElementById("mobileNextProposalButton");
const mobileProposalTime = document.getElementById("mobileProposalTime");
const mobileReviewBadge = document.getElementById("mobileReviewBadge");
const mobileCanonicalWords = document.getElementById("mobileCanonicalWords");
const mobileRawWords = document.getElementById("mobileRawWords");
const mobileSelectedLineWords = document.getElementById("mobileSelectedLineWords");
const mobileProposalMeta = document.getElementById("mobileProposalMeta");
const mobileAcceptButton = document.getElementById("mobileAcceptButton");
const mobileRejectButton = document.getElementById("mobileRejectButton");
const mobileUncertainButton = document.getElementById("mobileUncertainButton");
const mobileUndoButton = document.getElementById("mobileUndoButton");
const mobileLineSearch = document.getElementById("mobileLineSearch");
const mobileSearchResults = document.getElementById("mobileSearchResults");
const mobileShabadLines = document.getElementById("mobileShabadLines");
const mobileReviewStatus = document.getElementById("mobileReviewStatus");
const mobileDiagnostics = document.getElementById("mobileDiagnostics");
const mobileSelfTestButton = document.getElementById("mobileSelfTestButton");

const params = new URLSearchParams(window.location.search);
const requestedShabadId = params.get("shabad_id") || "";
let state = null;
let recordingId = params.get("recording_id") || "";
let selectedShabadId = requestedShabadId;
let shabadLockedToUrl = Boolean(requestedShabadId);
let reviewMode = reviewModeFromValue(
  params.get("review_mode") || window.localStorage.getItem("khoji-mobile-review-mode") || "unreviewed",
);
let proposals = [];
let proposalOffset = parseNonnegativeInt(params.get("proposal_offset") || "0");
const proposalLimit = 1000;
let currentProposalIndex = 0;
let currentAudioUrl = "";
let loopEnabled = false;
let suppressTimeSync = false;
let pendingSeek = null;
let shabadLoadInFlight = "";
let searchTimer = null;
let lastLoadDiagnostic = null;
let lastSaveDiagnostic = null;
let selfTestDiagnostic = null;
let lastReviewedProposalId = "";
let audioDiagnostic = "idle";

mobileRecordingSelect.addEventListener("change", async () => {
  recordingId = mobileRecordingSelect.value;
  selectedShabadId = "";
  shabadLockedToUrl = false;
  proposalOffset = 0;
  currentProposalIndex = 0;
  await loadMobileState({ chooseFirstUnreviewed: true });
});

mobileReviewMode.addEventListener("change", async () => {
  reviewMode = reviewModeFromValue(mobileReviewMode.value);
  window.localStorage.setItem("khoji-mobile-review-mode", reviewMode);
  proposalOffset = 0;
  currentProposalIndex = 0;
  await loadMobileState({ chooseFirstUnreviewed: true });
});

mobileBackButton.addEventListener("click", () => seekRelative(-5));
mobileForwardButton.addEventListener("click", () => seekRelative(5));
mobilePreviousProposalButton.addEventListener("click", () => moveProposal(-1));
mobileNextProposalButton.addEventListener("click", () => moveProposal(1));
mobilePlayClipButton.addEventListener("click", playCurrentProposal);
mobileLoopButton.addEventListener("click", () => {
  loopEnabled = !loopEnabled;
  mobileLoopButton.textContent = loopEnabled ? "Loop On" : "Loop Off";
  mobileLoopButton.setAttribute("aria-pressed", String(loopEnabled));
});

mobileAcceptButton.addEventListener("click", async () => reviewCurrentProposal("accept"));
mobileRejectButton.addEventListener("click", async () => reviewCurrentProposal("reject"));
mobileUncertainButton.addEventListener("click", async () => reviewCurrentProposal("uncertain"));
mobileUndoButton.addEventListener("click", undoLastReview);
mobileSelfTestButton.addEventListener("click", runSelfTest);

mobileLineSearch.addEventListener("input", () => {
  window.clearTimeout(searchTimer);
  const query = mobileLineSearch.value.trim();
  if (compactQueryLength(query) < 3) {
    mobileSearchResults.replaceChildren();
    return;
  }
  searchTimer = window.setTimeout(() => searchLines(query), 220);
});

mobileReviewAudio.addEventListener("timeupdate", () => {
  syncProposalToAudioTime();
  if (!loopEnabled) return;
  const proposal = currentProposal();
  if (!proposal) return;
  const start = Math.max(0, Number(proposal.token_start_ms || 0) / 1000 - 1.5);
  const end = Number(proposal.token_end_ms || 0) / 1000 + 3;
  if (mobileReviewAudio.currentTime > end) {
    seekTo(start, { suppressSync: true });
    mobileReviewAudio.play().catch(() => {});
  }
});
mobileReviewAudio.addEventListener("seeked", () => syncProposalToAudioTime({ force: true }));
for (const eventName of ["loadedmetadata", "playing", "pause", "waiting", "stalled", "error"]) {
  mobileReviewAudio.addEventListener(eventName, () => {
    audioDiagnostic = audioEventLabel(eventName);
    renderDiagnostics();
    if (eventName === "loadedmetadata") {
      applyPendingSeek();
    }
  });
}

loadMobileState({ chooseFirstUnreviewed: true }).catch((error) => {
  setStatus(error.message || "Could not load mobile review");
  lastLoadDiagnostic = { ok: false, error: error.message || String(error) };
  renderDiagnostics();
});

async function loadMobileState({
  chooseFirstUnreviewed = false,
  preserveProposalId = "",
  seekAfterLoad = true,
} = {}) {
  setStatus("Loading...");
  const startedAt = window.performance.now();
  const response = await fetch(mobileStateUrl());
  const rawPayload = await response.text();
  const payload = JSON.parse(rawPayload);
  lastLoadDiagnostic = {
    ok: response.ok && !payload.error,
    status: response.status,
    ms: Math.round(window.performance.now() - startedAt),
    bytes: new Blob([rawPayload]).size,
  };
  if (!response.ok || payload.error) {
    throw new Error(payload.error || "Could not load mobile review state");
  }
  state = payload;
  recordingId = state.recording.recording_id;
  selectedShabadId = state.shabad?.shabad_id || state.caption_teacher?.dominant_shabad_id || "";
  proposalOffset = Number(state.caption_teacher?.proposal_page?.offset || 0);
  proposals = state.caption_teacher?.proposals || [];
  if (preserveProposalId) {
    const preservedIndex = proposals.findIndex((proposal) => proposal.proposal_id === preserveProposalId);
    if (preservedIndex >= 0) {
      currentProposalIndex = preservedIndex;
    }
  } else if (chooseFirstUnreviewed && reviewMode !== "unreviewed") {
    currentProposalIndex = firstUnreviewedIndex();
  }
  if (currentProposalIndex >= proposals.length) {
    currentProposalIndex = Math.max(0, proposals.length - 1);
  }
  const nextAudioUrl = state.recording.audio_url;
  if (nextAudioUrl !== currentAudioUrl) {
    currentAudioUrl = nextAudioUrl;
    mobileReviewAudio.src = currentAudioUrl;
  }
  render();
  updateUrl();
  if (seekAfterLoad) {
    seekToCurrentProposal();
  }
  ensureCurrentProposalShabadLoaded();
  setStatus("Ready");
}

function mobileStateUrl() {
  const url = new URL("/api/mobile-review-state", window.location.origin);
  url.searchParams.set("recording_id", recordingId);
  url.searchParams.set("review_mode", reviewMode);
  url.searchParams.set("proposal_limit", String(proposalLimit));
  if (proposalOffset > 0) {
    url.searchParams.set("proposal_offset", String(proposalOffset));
  }
  if (selectedShabadId) {
    url.searchParams.set("shabad_id", selectedShabadId);
  }
  return url;
}

function updateUrl() {
  const url = new URL("/mobile-review", window.location.origin);
  url.searchParams.set("recording_id", recordingId);
  if (selectedShabadId) {
    url.searchParams.set("shabad_id", selectedShabadId);
  }
  if (reviewMode !== "unreviewed") {
    url.searchParams.set("review_mode", reviewMode);
  }
  if (proposalOffset > 0) {
    url.searchParams.set("proposal_offset", String(proposalOffset));
  }
  window.history.replaceState(null, "", `${url.pathname}${url.search}`);
}

function render() {
  renderRecordingPicker();
  renderHeader();
  renderProgress();
  renderProposal();
  renderShabadLines();
  renderButtons();
  renderDiagnostics();
}

function renderRecordingPicker() {
  const recordings = state?.recordings || [];
  if (!recordings.length) {
    const option = document.createElement("option");
    option.value = "";
    option.textContent = "No recordings found";
    mobileRecordingSelect.replaceChildren(option);
    mobileRecordingSelect.disabled = true;
    return;
  }
  mobileRecordingSelect.replaceChildren(...recordings.map((recording) => {
    const option = document.createElement("option");
    option.value = recording.recording_id;
    option.textContent = recordingOptionLabel(recording);
    return option;
  }));
  mobileRecordingSelect.value = recordingId;
  mobileRecordingSelect.disabled = false;
  mobileReviewMode.value = reviewMode;
}

function renderHeader() {
  mobileReviewTitle.textContent = state?.caption_teacher?.title
    || state?.shabad?.title
    || "Caption Review";
  mobileReviewMeta.textContent = [
    sourceLabel(currentRecording()),
    state?.caption_teacher?.video_id,
    state?.shabad?.raag,
    state?.shabad?.ang ? `Ang ${state.shabad.ang}` : "",
  ].filter(Boolean).join(" · ");
}

function renderProgress() {
  const page = proposalPage();
  const reviewed = Object.keys(reviewStatusMap()).length;
  const absoluteIndex = reviewMode === "unreviewed"
    ? currentProposalIndex + 1
    : page.offset + currentProposalIndex + 1;
  mobileProposalCounter.textContent = proposals.length
    ? `${absoluteIndex} / ${page.total}`
    : "0 / 0";
  const counts = state?.caption_teacher?.review_counts || {};
  const countText = Object.keys(counts).length
    ? Object.entries(counts).map(([key, value]) => `${key}: ${value}`).join(" · ")
    : `${reviewed} reviewed`;
  mobileReviewCounts.textContent = [
    reviewMode === "unreviewed"
      ? `${page.unreviewed_total} open`
      : `${page.reviewable_total} total`,
    countText,
  ].filter(Boolean).join(" · ");
}

function renderDiagnostics() {
  if (!mobileDiagnostics) return;
  const page = proposalPage();
  const load = lastLoadDiagnostic
    ? `${lastLoadDiagnostic.ok ? "ok" : "failed"} ${lastLoadDiagnostic.status || ""} ${lastLoadDiagnostic.ms || 0}ms ${formatBytes(lastLoadDiagnostic.bytes || 0)}`
    : "pending";
  const save = lastSaveDiagnostic
    ? `${lastSaveDiagnostic.ok ? "ok" : "failed"} ${lastSaveDiagnostic.status || ""} ${lastSaveDiagnostic.action || ""}`
    : "none";
  const selfTest = selfTestDiagnostic
    ? `${selfTestDiagnostic.ok ? "ok" : "failed"} ${selfTestDiagnostic.status || ""} ${selfTestDiagnostic.ms || 0}ms`
    : "not run";
  const failedChecks = (selfTestDiagnostic?.checks || [])
    .filter((check) => !check.ok)
    .map((check) => `${check.name}: ${check.detail || "failed"}`);
  mobileDiagnostics.textContent = [
    `url: ${window.location.href}`,
    `recording: ${recordingId || "none"}`,
    `source: ${state?.caption_teacher?.source_collection || "none"}`,
    `mode: ${reviewMode}`,
    `page: ${page.returned}/${page.total} returned, ${page.unreviewed_total} open, more=${page.has_more}`,
    `api: ${load}`,
    `self-test: ${selfTest}`,
    ...failedChecks.map((check) => `  ${check}`),
    `audio: ${audioDiagnostic}, t=${Math.round(mobileReviewAudio.currentTime || 0)}s`,
    `save: ${save}`,
  ].join("\n");
}

function renderProposal() {
  const proposal = currentProposal();
  if (!proposal) {
    mobileProposalTime.textContent = "--:--";
    mobileReviewBadge.textContent = reviewMode === "unreviewed" ? "Review complete" : "No proposals";
    mobileCanonicalWords.textContent = reviewMode === "unreviewed"
      ? "No unreviewed caption proposals"
      : "No reviewable caption proposals";
    mobileRawWords.textContent = "";
    mobileSelectedLineWords.textContent = "";
    mobileProposalMeta.textContent = reviewMode === "unreviewed"
      ? "Switch to all proposals to audit earlier review decisions."
      : "";
    return;
  }
  const review = reviewForProposal(proposal);
  mobileProposalTime.textContent = msRange(proposal.token_start_ms, proposal.token_end_ms);
  mobileReviewBadge.textContent = review
    ? `Reviewed: ${review.action}`
    : reviewTierLabel(proposal);
  mobileReviewBadge.className = [
    "mobile-review-badge",
    review ? `reviewed-${review.action}` : "",
  ].filter(Boolean).join(" ");
  const captionPhrase = wordsText(proposal.raw_caption_words);
  const selectedLine = wordsText(proposal.canonical_words) || "No canonical match";
  mobileCanonicalWords.textContent = selectedLine;
  mobileRawWords.textContent = captionPhrase || "No caption phrase";
  mobileSelectedLineWords.textContent = selectedLine;
  mobileProposalMeta.textContent = [
    proposal.candidate_line_id || "unresolved",
    wordRangeText(proposal),
    proposal.status,
    proposal.review_tier,
    formatConfidence(proposal.confidence),
    proposal.alignment_reason,
  ].filter(Boolean).join(" · ");
}

function renderShabadLines() {
  const lines = state?.shabad?.lines || [];
  const proposal = currentProposal();
  mobileShabadLines.replaceChildren(...lines.map((line) => mobileShabadLineElement(line, proposal)));
}

function mobileShabadLineElement(line, proposal) {
  const card = document.createElement("div");
  card.dataset.lineId = line.line_id;
  card.className = [
    "mobile-shabad-line",
    proposal?.candidate_line_id === line.line_id ? "candidate" : "",
    teacherWordRangeForLine(proposal, line.line_id) ? "teacher-word-line" : "",
  ].filter(Boolean).join(" ");

  const order = document.createElement("button");
  order.type = "button";
  order.className = "mobile-line-order-button";
  order.textContent = String(line.order);
  order.addEventListener("click", () => reviewCurrentProposal("correct", line.line_id));

  const content = document.createElement("div");
  content.className = "mobile-line-content";

  const words = document.createElement("div");
  words.className = "mobile-word-strip";
  words.append(...mobileLineWordButtons(line, proposal));

  const subtext = document.createElement("div");
  subtext.className = "mobile-line-subtext";
  subtext.textContent = proposal?.candidate_line_id === line.line_id
    ? "Tap a highlighted word to reject this citation."
    : "";

  content.append(words, subtext);
  card.append(order, content);
  return card;
}

function mobileLineWordButtons(line, proposal) {
  const range = teacherWordRangeForLine(proposal, line.line_id);
  const words = Array.isArray(line.word_units) && line.word_units.length
    ? line.word_units
    : String(line.text || line.gurmukhi || "").split(/\s+/).filter(Boolean);
  if (!words.length) {
    const button = document.createElement("button");
    button.type = "button";
    button.className = "mobile-word whole-line";
    button.textContent = line.text || line.gurmukhi || line.line_id;
    button.addEventListener("click", () => reviewCurrentProposal("correct", line.line_id));
    return [button];
  }
  return words.map((word, index) => {
    const isCurrent = Boolean(range && index >= range.start && index < range.end);
    const button = document.createElement("button");
    button.type = "button";
    button.className = [
      "mobile-word",
      isCurrent ? "teacher-current" : "",
    ].filter(Boolean).join(" ");
    button.textContent = word;
    button.setAttribute(
      "aria-label",
      isCurrent
        ? `Reject word citation ${word}`
        : `Correct current proposal to line ${line.order}`,
    );
    button.addEventListener("click", () => {
      if (isCurrent) {
        rejectCurrentWordCitation(line, index, word);
        return;
      }
      reviewCurrentProposal("correct", line.line_id);
    });
    return button;
  });
}

function renderButtons() {
  const proposal = currentProposal();
  const hasProposal = Boolean(proposal);
  mobilePreviousProposalButton.disabled = !hasProposal || (currentProposalIndex <= 0 && proposalOffset <= 0);
  mobileNextProposalButton.disabled = !hasProposal || (
    currentProposalIndex >= proposals.length - 1
    && !proposalPage().has_more
  );
  mobilePlayClipButton.disabled = !hasProposal;
  mobileAcceptButton.disabled = !hasProposal || !proposal.candidate_line_id;
  mobileRejectButton.disabled = !hasProposal;
  mobileUncertainButton.disabled = !hasProposal;
  mobileUndoButton.disabled = !lastReviewedProposalId;
}

async function rejectCurrentWordCitation(line, wordIndex, word) {
  const proposal = currentProposal();
  if (!proposal) return;
  const range = teacherWordRangeForLine(proposal, line.line_id);
  const note = [
    "word_reject",
    `line_id=${line.line_id}`,
    `word_index=${wordIndex}`,
    `word=${word}`,
    range ? `proposal_range=${range.start}:${range.end}` : "",
  ].filter(Boolean).join(" ");
  await reviewCurrentProposal("reject", "", note);
}

async function reviewCurrentProposal(action, correctedLineId = "", note = "") {
  const proposal = currentProposal();
  if (!proposal) return;
  setStatus("Saving review...");
  const response = await fetch("/api/caption-review", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      recording_id: recordingId,
      proposal_id: proposal.proposal_id,
      action,
      corrected_line_id: correctedLineId,
      note,
    }),
  });
  const payload = await response.json();
  lastSaveDiagnostic = {
    ok: response.ok && !payload.error,
    status: response.status,
    action,
    note,
    proposal_id: proposal.proposal_id,
  };
  if (!response.ok || payload.error) {
    setStatus(payload.error || "Could not save review");
    renderDiagnostics();
    return;
  }
  lastReviewedProposalId = proposal.proposal_id;
  state.caption_teacher.review_status_by_proposal = payload.review_status_by_proposal || {};
  state.caption_teacher.review_counts = payload.review_counts || {};
  if (reviewMode === "unreviewed") {
    await loadMobileState();
  } else {
    render();
    moveProposal(1, { skipReviewed: true });
  }
  setStatus(note.startsWith("word_reject") ? "Word citation rejected" : "Review saved");
}

async function undoLastReview() {
  if (!lastReviewedProposalId) return;
  setStatus("Undoing review...");
  const response = await fetch("/api/caption-review", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      recording_id: recordingId,
      proposal_id: lastReviewedProposalId,
      action: "unreview",
    }),
  });
  const payload = await response.json();
  lastSaveDiagnostic = {
    ok: response.ok && !payload.error,
    status: response.status,
    action: "unreview",
    proposal_id: lastReviewedProposalId,
  };
  if (!response.ok || payload.error) {
    setStatus(payload.error || "Could not undo review");
    renderDiagnostics();
    return;
  }
  state.caption_teacher.review_status_by_proposal = payload.review_status_by_proposal || {};
  state.caption_teacher.review_counts = payload.review_counts || {};
  lastReviewedProposalId = "";
  await loadMobileState();
  setStatus("Review undone");
}

async function runSelfTest() {
  setStatus("Running self test...");
  const startedAt = window.performance.now();
  const url = new URL("/api/mobile-review-self-test", window.location.origin);
  if (recordingId) url.searchParams.set("recording_id", recordingId);
  const response = await fetch(url);
  const payload = await response.json();
  selfTestDiagnostic = {
    ok: response.ok && payload.ok === true,
    status: response.status,
    ms: Math.round(window.performance.now() - startedAt),
    checks: payload.checks || [],
  };
  renderDiagnostics();
  if (!response.ok || payload.error) {
    setStatus(payload.error || "Self test failed");
    return;
  }
  setStatus(payload.ok ? "Self test passed" : "Self test found an issue");
}

async function searchLines(query) {
  setStatus("Searching...");
  const url = new URL("/api/search-lines", window.location.origin);
  url.searchParams.set("q", query);
  url.searchParams.set("top_k", "12");
  const response = await fetch(url);
  const payload = await response.json();
  if (!response.ok || payload.error) {
    setStatus(payload.error || "Search failed");
    return;
  }
  const results = payload.results || [];
  mobileSearchResults.replaceChildren(...results.map((line) => mobileShabadLineElement(line, currentProposal())));
  setStatus(results.length ? "Search ready" : "No matches");
}

function moveProposal(delta, { skipReviewed = false } = {}) {
  if (!proposals.length) return;
  if (delta < 0 && currentProposalIndex <= 0 && proposalOffset > 0) {
    proposalOffset = Math.max(0, proposalOffset - proposalLimit);
    currentProposalIndex = proposalLimit - 1;
    loadMobileState().catch((error) => setStatus(error.message || "Could not load previous page"));
    return;
  }
  if (
    delta > 0
    && currentProposalIndex >= proposals.length - 1
    && proposalPage().has_more
  ) {
    proposalOffset += proposalLimit;
    currentProposalIndex = 0;
    loadMobileState().catch((error) => setStatus(error.message || "Could not load next page"));
    return;
  }
  let nextIndex = clamp(currentProposalIndex + delta, 0, proposals.length - 1);
  if (skipReviewed) {
    const direction = delta >= 0 ? 1 : -1;
    while (
      nextIndex >= 0
      && nextIndex < proposals.length
      && reviewForProposal(proposals[nextIndex])
    ) {
      nextIndex += direction;
    }
    nextIndex = clamp(nextIndex, 0, proposals.length - 1);
  }
  currentProposalIndex = nextIndex;
  ensureCurrentProposalShabadLoaded();
  render();
  seekToCurrentProposal();
  scrollCurrentShabadLineIntoView();
}

function seekToCurrentProposal() {
  const proposal = currentProposal();
  if (!proposal) return;
  seekTo(Math.max(0, Number(proposal.token_start_ms || 0) / 1000 - 1.5));
}

async function playCurrentProposal() {
  const proposal = currentProposal();
  if (!proposal) return;
  try {
    setStatus("Loading audio...");
    const playPromise = startUserActivatedPlayback();
    await ensureAudioMetadata();
    seekToCurrentProposal();
    await playPromise;
    setStatus("Playing segment");
  } catch (error) {
    setStatus(error.message || "Tap the audio control to start playback");
  }
}

function startUserActivatedPlayback() {
  if (mobileReviewAudio.readyState < 1) {
    audioDiagnostic = "loading metadata";
    renderDiagnostics();
    mobileReviewAudio.load();
  }
  return mobileReviewAudio.play();
}

function ensureAudioMetadata() {
  if (mobileReviewAudio.readyState >= 1) {
    return Promise.resolve();
  }
  audioDiagnostic = "loading metadata";
  renderDiagnostics();
  return new Promise((resolve, reject) => {
    const timeout = window.setTimeout(() => {
      cleanup();
      reject(new Error("Audio metadata did not load yet"));
    }, 15000);
    const cleanup = () => {
      window.clearTimeout(timeout);
      mobileReviewAudio.removeEventListener("loadedmetadata", onLoaded);
      mobileReviewAudio.removeEventListener("error", onError);
    };
    const onLoaded = () => {
      cleanup();
      resolve();
    };
    const onError = () => {
      cleanup();
      reject(new Error("Audio could not load"));
    };
    mobileReviewAudio.addEventListener("loadedmetadata", onLoaded);
    mobileReviewAudio.addEventListener("error", onError);
  });
}

function seekRelative(deltaSeconds) {
  seekTo((mobileReviewAudio.currentTime || 0) + deltaSeconds);
}

function seekTo(seconds, { suppressSync: shouldSuppressSync = false } = {}) {
  if (mobileReviewAudio.readyState < 1) {
    pendingSeek = { seconds, suppressSync: shouldSuppressSync };
    audioDiagnostic = "loading metadata";
    renderDiagnostics();
    mobileReviewAudio.load();
    return;
  }
  const duration = Number.isFinite(mobileReviewAudio.duration) ? mobileReviewAudio.duration : Number.MAX_SAFE_INTEGER;
  suppressTimeSync = shouldSuppressSync;
  try {
    mobileReviewAudio.currentTime = clamp(seconds, 0, duration);
    if (!shouldSuppressSync) {
      syncProposalToAudioTime({ force: true });
    }
  } finally {
    suppressTimeSync = false;
  }
}

function applyPendingSeek() {
  if (!pendingSeek) return;
  const nextSeek = pendingSeek;
  pendingSeek = null;
  seekTo(nextSeek.seconds, { suppressSync: nextSeek.suppressSync });
}

function syncProposalToAudioTime({ force = false } = {}) {
  if (suppressTimeSync || !proposals.length) return;
  const nextIndex = proposalIndexAtTime((mobileReviewAudio.currentTime || 0) * 1000);
  if (nextIndex < 0 || (!force && nextIndex === currentProposalIndex)) return;
  currentProposalIndex = nextIndex;
  ensureCurrentProposalShabadLoaded();
  renderProgress();
  renderProposal();
  renderShabadLines();
  renderButtons();
  renderDiagnostics();
  if (!mobileReviewAudio.paused) {
    scrollCurrentShabadLineIntoView();
  }
}

async function ensureCurrentProposalShabadLoaded() {
  if (shabadLockedToUrl) return;
  const proposal = currentProposal();
  const candidateShabadId = proposal?.candidate_shabad_id || "";
  if (
    !candidateShabadId
    || candidateShabadId === state?.shabad?.shabad_id
    || candidateShabadId === shabadLoadInFlight
  ) {
    return;
  }
  shabadLoadInFlight = candidateShabadId;
  selectedShabadId = candidateShabadId;
  try {
    await loadMobileState({
      preserveProposalId: proposal.proposal_id || "",
      seekAfterLoad: false,
    });
  } catch (error) {
    setStatus(error.message || "Could not load proposal shabad");
  } finally {
    shabadLoadInFlight = "";
  }
}

function teacherWordRangeForLine(proposal, lineId) {
  if (!proposal || proposal.candidate_line_id !== lineId) return null;
  const start = Number(proposal.word_start_index);
  const end = Number(proposal.word_end_index);
  if (!Number.isInteger(start) || !Number.isInteger(end) || end <= start) return null;
  return { start, end };
}

function scrollCurrentShabadLineIntoView() {
  const lineId = currentProposal()?.candidate_line_id || "";
  if (!lineId || mobileLineSearch.value.trim()) return;
  const selector = `.mobile-shabad-line[data-line-id="${cssEscape(lineId)}"]`;
  const element = mobileShabadLines.querySelector(selector);
  if (element) {
    element.scrollIntoView({ block: "center", behavior: mobileReviewAudio.paused ? "auto" : "smooth" });
  }
}

function proposalIndexAtTime(timeMs) {
  const numericTime = Number(timeMs || 0);
  const activeIndex = proposals.findIndex((proposal) => {
    const start = Number(proposal.token_start_ms || 0);
    const end = Number(proposal.token_end_ms || 0);
    return numericTime >= start && numericTime <= Math.max(start, end);
  });
  if (activeIndex >= 0) return activeIndex;

  let nearestIndex = -1;
  let nearestDistance = Number.POSITIVE_INFINITY;
  proposals.forEach((proposal, index) => {
    const start = Number(proposal.token_start_ms || 0);
    const end = Number(proposal.token_end_ms || start);
    const distance = numericTime < start ? start - numericTime : numericTime - end;
    if (distance >= 0 && distance < nearestDistance) {
      nearestDistance = distance;
      nearestIndex = index;
    }
  });
  return nearestDistance <= 6000 ? nearestIndex : -1;
}

function currentProposal() {
  return proposals[currentProposalIndex] || null;
}

function currentRecording() {
  return (state?.recordings || []).find((recording) => recording.recording_id === recordingId) || null;
}

function reviewableProposals(rawProposals) {
  const reviewable = rawProposals
    .filter((proposal) => isCaptionProposalReviewable(proposal))
    .sort((left, right) => Number(left.token_start_ms || 0) - Number(right.token_start_ms || 0));
  return reviewable.length ? reviewable : rawProposals;
}

function firstUnreviewedIndex() {
  const index = proposals.findIndex((proposal) => !reviewForProposal(proposal));
  return index >= 0 ? index : 0;
}

function proposalPage() {
  return state?.caption_teacher?.proposal_page || {
    offset: proposalOffset,
    limit: proposalLimit,
    returned: proposals.length,
    total: proposals.length,
    reviewable_total: proposals.length,
    unreviewed_total: proposals.length,
    has_more: false,
  };
}

function reviewModeFromValue(value) {
  return value === "all" ? "all" : "unreviewed";
}

function audioEventLabel(eventName) {
  if (eventName === "loadedmetadata") return "metadata ready";
  if (eventName === "playing") return "playing";
  if (eventName === "pause") return "paused";
  if (eventName === "waiting") return "buffering";
  if (eventName === "stalled") return "stalled";
  if (eventName === "error") return "error";
  return eventName;
}

function parseNonnegativeInt(value) {
  const parsed = Number.parseInt(value, 10);
  return Number.isFinite(parsed) ? Math.max(0, parsed) : 0;
}

function reviewForProposal(proposal) {
  return reviewStatusMap()[proposal?.proposal_id || ""] || null;
}

function reviewStatusMap() {
  return state?.caption_teacher?.review_status_by_proposal || {};
}

function isCaptionProposalTrainingSafe(proposal) {
  return proposal.training_candidate === true
    || ["exact", "orthographic_variant", "sequence_safe"].includes(proposal.status);
}

function isCaptionProposalReviewable(proposal) {
  return isCaptionProposalTrainingSafe(proposal)
    || ["contextual_guess", "matched", "corrected"].includes(proposal.status);
}

function recordingOptionLabel(recording) {
  const source = sourceLabel(recording);
  const title = recording.video_id || recording.clip_id || recording.recording_id;
  const shabad = recording.shabad_title || recording.raag || "Unmatched";
  const duration = recording.duration_ms ? formatClock(recording.duration_ms / 1000) : "";
  return [source, title, shabad, duration].filter(Boolean).join(" · ");
}

function sourceLabel(recording) {
  if (!recording) return "";
  if (recording.source_collection === "sgpc_harmandir_sahib") return "SGPC";
  if (recording.source_collection) return recording.source_collection;
  return "";
}

function reviewTierLabel(proposal) {
  return String(proposal.review_tier || proposal.status || "unreviewed").replace("_", " ");
}

function compactQueryLength(value) {
  return value.replace(/\s+/g, "").length;
}

function wordsText(words) {
  return Array.isArray(words) ? words.filter(Boolean).join(" ") : "";
}

function formatConfidence(value) {
  return `${Math.round(Number(value || 0) * 100)}%`;
}

function wordRangeText(proposal) {
  const start = Number(proposal?.word_start_index);
  const end = Number(proposal?.word_end_index);
  if (!Number.isInteger(start) || !Number.isInteger(end) || end <= start) return "";
  return `words ${start}:${end}`;
}

function cssEscape(value) {
  if (window.CSS?.escape) return window.CSS.escape(value);
  return String(value).replace(/["\\]/g, "\\$&");
}

function msRange(startMs, endMs) {
  return `${formatClock(Number(startMs || 0) / 1000)} -> ${formatClock(Number(endMs || 0) / 1000)}`;
}

function formatClock(seconds) {
  const safe = Math.max(0, Number(seconds || 0));
  const minutes = Math.floor(safe / 60);
  const wholeSeconds = Math.floor(safe % 60);
  return `${minutes}:${String(wholeSeconds).padStart(2, "0")}`;
}

function formatBytes(bytes) {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${Math.round(bytes / 1024)} KB`;
  return `${(bytes / 1024 / 1024).toFixed(1)} MB`;
}

function clamp(value, min, max) {
  return Math.min(max, Math.max(min, value));
}

function setStatus(text) {
  mobileReviewStatus.textContent = text;
}
