# YouTube-First Bulk Line Labeling

Updated: 2026-10-12. Current direction: no native collection app. Reuse downloaded
SGPC broadcasts and original Punjabi YouTube captions, then produce conservative
audio-grounded line labels at scale. This supersedes the iPhone collection path
in the [fine-tuning plan](embeddinggemma2_finetuning_and_collection_plan.md).

## Current Checkpoint: Cached Repair Pilot Complete

The user authorized the cached-evidence pilot and Gemini for a subsequent paid
audio pass. The pilot itself made **zero new API calls**. Its machine-generated
proposals are ready for a small listener audit, not certified training labels.
See the [pilot report and audit instructions](cached_label_repair_pilot_20261012.md).

- Reprocessed the fixed 60-window sample against all 60,555 SGGS lines, with
  other canonical sources used only to diagnose source ambiguity/out-of-scope
  phrases. Kept model content Gurmukhi-only.
- Produced 34 candidate intervals in 15 windows: 23 with one line ID and 11
  with text-equivalent IDs retained. Caption-estimated coverage is 159.994
  seconds, not verified kirtan duration.
- Retained 45 windows outside the proposed-label queue. Missing teachers,
  disagreement, no-voice predictions and source ambiguity do not force a label.
- Added `/repair-review` and a link from `/labeler`, with full-shabad context,
  original audio, separate identity/timing/audio-kind decisions, and an
  append-only human audit log. Existing corrections are not overwritten.
- Repeated the repair and obtained byte-identical proposals. All 133 Python
  tests pass; browser playback/seeking and the audit form were checked at
  desktop and mobile widths. Browser test submissions were intercepted; no
  synthetic human approvals were written to the real pilot.

The next acoustic pass should prioritize missing/conflicting evidence with
Gemini. Do not automatically submit every excluded clip: confidently diagnosed
out-of-scope text and no-voice candidates usually need only a sampled check.
Record a bounded call count and cost estimate before a new paid batch. There is
no running paid batch or scheduled job. Human auditing measures the filter's
quality; it is not a requirement to clear the entire uncertainty queue.

## What Was Checked Now

The useful next step is not another large download. There is already a local
51.343-hour pool from six SGPC broadcasts on July 6, 7, 9, 10, 11, and 12, 2026.
It sits outside the smaller retrieval-training manifest counted previously.
That earlier 2.66-hour count was not a count of all downloaded teacher evidence.

The production teacher manifest contains 6,162 non-overlapping 30-second windows
(including short final windows). Legacy classifications are:

| Legacy decision | Windows | Hours | What it actually establishes |
| --- | ---: | ---: | --- |
| `goldish_canonical` | 697 | 5.8083 | A prior audio teacher agreed with sanitized text under the old heuristic |
| `goldish_raw_caption` | 673 | 5.6083 | A prior audio teacher agreed with raw captions; canonical IDs are not thereby verified |
| `provisional_sanitizer` | 3,050 | 25.4167 | No independent audio-teacher call for that window |
| `human_review` | 1,498 | 12.4823 | Still unresolved |
| `abstain_no_voice` | 244 | 2.0274 | Machine-proposed no-voice intervals, not listener-verified negatives |

Hours are rounded separately. Raw material is plentiful; **verified exact-line
labels are the bottleneck**. None of these names establishes human gold.

Observed issues:

- 122 of the 673 `goldish_raw_caption` windows contain a decisive shabad
  disagreement between the prior audio teacher's corpus retrieval and the
  sanitizer. They need adjudication, not automatic canonical promotion.
- 538 of 697 `goldish_canonical` windows overlap proposals for several canonical
  lines. This can be perfectly normal singing, but it makes a single label for
  the whole 30-second audio window inappropriate.
- The old evaluator accepts loose character coverage of 0.75 before checking
  all candidate conflicts; its promotion also uses self-reported model
  confidence. These are uncalibrated agreement heuristics, not exact-line truth.
- A sampled window, `90oLpc60mpc:0000.000-0030.000`, contains repeated
  `ਦੂਜਾ ਨਹੀਂ ਕੋਈ` in the stored audio-teacher transcript and similar raw captions.
  The sanitizer adds `ਜੀਉ` and substitutes fragments from `SGGS:0TQ`. This is a
  visible text-evidence conflict, not a new listening judgment.
- Another sample, `7wlNZ3VCSWQ:17490.000-17520.000`, has largely agreeing repeated
  fragments from `SGGS:HA56`, with orthographic differences. This is a useful
  verification candidate, not evidence that strict word matching is sufficient.
- JSON3 caption parsing can evenly divide multiword events into word times.
  Those are interpolated timestamps, not measured acoustic word boundaries.

Evidence: [legacy summary](../data/phase1/gemini_audio_teacher/production_50h_20260706_12/production_audit_summary.json),
[legacy manifest](../data/phase1/gemini_audio_teacher/production_50h_20260706_12/final_label_manifest.jsonl),
[current audit inventory](../data/phase1/youtube_quality_audit/20261009/pool_audit/inventory.json),
[balanced review packets](../data/phase1/youtube_quality_audit/20261009/pool_audit/review_packets.jsonl).
Data artifacts stay local/ignored. Current proposals and historical teacher
inputs may differ; the audit fingerprints current files but does not invent
missing historical provenance.

### Source availability and visible captions

Live `yt-dlp` inspection of `4lXmx8P5r-Y` still returns Punjabi `pa-orig` and
`pa` automatic-caption tracks and no human subtitle track; `live_chat` is not
a transcript. Metadata for the six downloaded broadcasts shows the same track
categories. These are not independent Punjabi annotators, and the many translated
language tracks must not be treated as extra evidence.

A fresh two-second video sample from `7wlNZ3VCSWQ` around 01:00 shows the temple,
SGPC logo, and a clock, but no Gurbani overlay. That establishes only this sampled
moment; it does not prove the entire broadcast or channel lacks visible text.
Do not build the bulk path around OCR until several intervals demonstrate a
useful overlay. [Inspected frame](../data/phase1/youtube_quality_audit/20261009/visual_sample/7wlNZ3VCSWQ.png).

## OpenAI Subscription: Tested Boundary

The installed Codex CLI reports `Logged in using ChatGPT`. Its non-interactive
interface exposes image attachments and structured outputs, but no audio-file
flag. A separate blind capability probe passed an existing MP3 using the native
agent `local_audio` attachment. The receiving model explicitly reported that
audio content was omitted because audio input was unsupported, and returned no
transcription. **Direct acoustic labeling through that tested subscription path
is unavailable in this session.** This is not a blanket claim about every
ChatGPT product or future audio-capable integration.

Use subscription-backed Codex for canonical candidate adjudication, text conflict
audits, OCR/image checks where useful, and pipeline implementation. Mark every
text-only review as `audio_verified=false`. No number of text-only reviewers can
certify what a recording contains. Do not convert a waveform to an image and
call the resulting guess a listening judgment.

OpenAI documents subscription and API-key authentication as different access
paths, with API-key usage billed through the Platform account. The transcription
endpoint is a separate API workflow. Do not extract subscription credentials,
assume transcription is included, or silently start billable API jobs. No paid
OpenAI/Gemini calls were made for this revisit.
[Codex authentication](https://learn.chatgpt.com/docs/auth),
[structured non-interactive output](https://learn.chatgpt.com/docs/non-interactive-mode),
[audio transcription API](https://developers.openai.com/api/docs/guides/speech-to-text).

The subscription-only path therefore uses existing audio-teacher results plus
local audio models, with Codex auditing their text evidence. A new hosted audio
teacher is optional and requires a separate access/budget decision.

## Revised Pipeline

### 1. Reuse and isolate evidence

Use the six existing broadcasts first. Keep the June calibration recordings
separate; they have already influenced previous tuning and are not fresh final
tests. Reserve whole untouched future recording dates for final evaluation.
Group repeated uploads/re-recordings of one performance before splitting.

Retain immutable raw Punjabi captions, audio, previous blind transcripts, and
every canonical proposal. Select one original-language track; never replace the
raw evidence with sanitized text. Save hashes, track type, model revision,
timestamps, and whether an observation was blind to the proposed label.

Filter katha, announcements, Ardaas, instrumental periods, and out-of-scope text
at interval level: a video titled Kirtan is not proof that every minute is sung
SGGS. Other canonical sources can diagnose out-of-scope content, but do not
silently become SGGS training labels or change the product's output catalogue.

### 2. Identify shabad blocks before individual lines

Use several nearby caption phrases plus independently obtained audio evidence
to retrieve a small set of shabads. Retain alternatives and permit a source
transition. Once a block has support, align inside it rather than repeatedly
allowing single noisy words to jump across the entire corpus.

This is candidate generation, not correctness certification. Do not let a
wrong early lock rewrite the rest of a performance; contradictory distinctive
words should reopen candidate selection or cause abstention.

### 3. Obtain blind acoustic evidence cheaply

Reuse saved blind Gemini results without new API calls. Smoke-test the existing
local SURT path, then evaluate a Gurmukhi-capable CTC family as an additional
teacher/aligner if needed. Neither is a gold oracle, and a model fine-tuned on
YouTube captions may share the captions' errors or training recordings.

For new audio, batch short overlapping chunks locally, caching raw transcripts
before revealing captions or canonical candidates. Reconcile overlap while
preserving genuine repetitions. Use longer neighboring context for uncertain
shabad identity, but never turn a five-minute transcript into one line label.
Route disagreements and a random sample of agreements to another available
acoustic teacher. Do not spend expensive review uniformly on all hours.

Any new model needs a checkpoint/tokenizer/sample-rate/precision smoke test and
measured throughput on this Mac. Research identifies options but does not prove
compatibility or performance. [Tool research](youtube_label_quality_research.md#offline-tools-worth-a-bounded-pilot).

### 4. Let Codex adjudicate constrained evidence

Prepare small review packets containing raw Gurmukhi captions, blind ASR text,
candidate canonical lines, provenance, and disagreement reasons. Require a
structured outcome: supported candidate, contradicted, ambiguous, non-SGGS, or
insufficient evidence. Require supporting observed words and unsupported
insertions, not a rewritten fluent verse. Allow sets of text-equivalent IDs.

Codex may reject implausible substitutions and distinguish spelling variation
from different words. It may not invent missing words, complete the rest of a
shabad from memory, certify audio, or generate precise word timestamps from
text. Another text prompt is not a second acoustic vote. Retain review logs and
never overwrite the raw teacher output.

### 5. Resolve timing after identity

Convert accepted performed phrases into a native-Gurmukhi alignment target,
preserving repeats, omissions, and jumps. Use caption offsets as coarse search
regions and measure any lag. Compare alignment evidence with genuine competing
lines and unknown audio; forcing supplied text onto audio is not verification.

Prefer conservative single-line interiors for embedding training. Split windows
containing multiple lines; retain parent recording offsets and timing uncertainty.
Only claim full-line or word-level supervision when actually supported. A phrase
can be enough for a line-retrieval positive without being a complete transcript.

### 6. Gate silver exports and protect gold tests

Keep separate quality dimensions: line identity, acoustic support, boundary
quality, source scope, and reviewer provenance. Initial tiers:

- `weak_caption`: caption/canonical proposals only.
- `audio_corroborated_silver`: agreement from available acoustic evidence with
  calibrated acceptance rules and conservative timing; still machine labels.
- `human_verified_line`: independently listened line identity.
- `human_verified_timing`: additionally checked boundaries.
- `quarantined`: conflict, unsupported substitutions, ambiguous/out-of-scope
  content, or inadequate audio evidence.

Use a small, stratified listener audit to calibrate the automatic filter, not
manual labeling of every hour. Then audit a fresh random accepted sample to
estimate precision. A proposed gate is at least 98% accepted exact-line precision
with coverage and recording-cluster uncertainty reported. 150 independent,
error-free cases would give an approximately 98% one-sided 95% lower bound;
many clips from six recordings are not automatically independent. If independent
auditing is unavailable, export only explicitly unverified silver, not a
"high-quality verified" claim.

The first collection target remains **5-10 accepted lexical hours**, now extracted
from recordings already available rather than daily phone use. Accepting only
10-20% of 51 hours could meet that target; this is arithmetic, not measured yield.
Do not extrapolate the old 11.4-hour agreement pool into verified line hours.

Build positives and hard negatives only after this gate. Preserve equivalent
canonical positives and partial-phrase ambiguity; use same-shabad, similar-word,
model-confusion, and random negatives as defined in the fine-tuning plan.

## Work Completed on October 9

- Refreshed YouTube caption availability for the known June broadcast and source
  metadata for the July 12 replay, without downloading full recordings again.
- Inspected one small July video sample for visual-caption feasibility.
- Verified the current subscription audio-attachment limitation directly.
- Added and ran a non-destructive audit over all 6,162 cached windows.
- Prepared 60 reproducible packets, two per video/legacy-decision stratum, for
  review. This is a balanced triage sample, not a population accuracy estimate.
- Added ten automated tests for audit invariants. Source labels and the live
  labeler were not changed; no training set or new gold labels were published.

Run from the repository, using a fresh output directory each time:

```sh
.venv/bin/python scripts/audit_youtube_teacher_pool.py \
  --output data/phase1/youtube_quality_audit/next_run
```

The audit's conservative screen routes 6,160 windows to evidence resolution and
two to line/timing verification. **This is not an error rate.** Multiple valid
lines, orthographic differences, and unverified timing all trigger further work;
the screen intentionally cannot promote a row to training or gold. Current
proposal evidence and legacy agreement metrics are separate observations.

## Next Execution Checkpoints

| Checkpoint | Deliverable | Gate before expansion |
| --- | --- | --- |
| A. Evidence audit | Inventory and 60 review packets | Completed here; no implied acoustic certification |
| B. Cached repair pilot | Completed: 34 proposed intervals, 45 excluded windows, separate audit page | Listener audit still pending; do not equate agreement, coverage or test passes with label accuracy |
| B2. Targeted acoustic repair | Bounded Gemini pass over missing/conflicting evidence and sampled agreements/exclusions; optional local comparison | Preserve blind transcripts, measure unsupported completions and line/timing precision; report cost and unknowns |
| C. Line segmentation and conservative silver export | Timestamped line/phrase interiors linked to original audio, visible in existing labeler | Correct canonical scope; no multi-line clip forced to one line; calibrated precision/coverage and negative checks |
| D. Reprocess existing 51-hour pool | Versioned silver manifest, uncertainty queue, 5-10 usable hours if yield permits | Random accepted-sample audit passes; preserve whole-date holdouts and raw evidence |
| E. Expand and fine-tune | Additional captioned SGPC replays only as needed, then model learning curves | Improvement on untouched audio, not agreement with training teachers |

All bulk artifacts remain on local/ignored storage; use the Yuvi SSD for large
new media/model caches. Record resumable stage outputs, checksums, model revisions,
and failure states. Do not overwrite source labels, auto-promote model agreement,
schedule daily work, invoke paid APIs, or publish data without the corresponding
authorization. Gemini use is authorized, but no new paid call was needed for
the cached pilot. No future watcher or goal was created in this task.
