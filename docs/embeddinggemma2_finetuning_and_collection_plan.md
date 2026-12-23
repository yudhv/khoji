# EmbeddingGemma 2 Fine-Tuning and Data Collection Plan

Direction update, 2026-10-09: the user has dropped the native collection app.
The active acquisition path is the
[YouTube-first bulk labeling plan](youtube_bulk_labeling_plan.md), reusing an
existing 51-hour teacher-evidence pool. The iPhone design below is parked
historical work, not a dependency. Training, negative sampling, and held-out
evaluation requirements remain in effect.

Date: 2026-10-08. Status: proposed execution plan, not an implemented collector
or a trained model. Data counts and frozen-model results below were inspected
locally. Collection budgets and acceptance targets are engineering proposals,
not published sample-complexity guarantees.

## Decision

Run a bounded **audio-to-canonical-Gurmukhi contrastive fine-tuning experiment**.
Obtain supervision from captioned SGPC recordings, blind acoustic evidence,
conservative canonical alignment, and an independently audited quality gate.
Keep the current recognizer available until the candidate passes held-out
evaluation. No native collection app is planned.

We already have enough data to test the training machinery. We do not yet have
enough independently checked, diverse sung data to establish reliable exact-line
recognition. Do not wait for hundreds of hours before the first experiment, and
do not assume downloading hundreds of hours solves label quality.

Recognition remains audio/Gurmukhi in, canonical IDs/Gurmukhi out. No English
translation, transliteration, generated transcript, title, performer, or source
ID enters the recognition model. Metadata may control splits and audits.

## 1. Baseline Evidence

The completed frozen test used `google/embeddinggemma-2`, revision
`914f7f89142e33e77833254d9c9b90c3cef7303b`, with vision disabled, prompt-free
Gurmukhi, and a 60,555-line index containing 55,847 distinct normalized texts
across 5,549 shabads. No weights were trained.

| Evaluation slice | Spans | Full-corpus exact-line top-1 | Line top-1 with correct shabad supplied |
| --- | ---: | ---: | ---: |
| Kahe, existing manual labels | 21 | 4.8% | 76.2% |
| Salok, existing manual labels | 37 | 40.5% | 89.2% |
| Combined manual-local | 58 | 27.6% | 84.5% |
| Caption-derived held-out sample | 40 | 10.0% | 60.0% |

Evidence: [report](../data/phase1/eval/embeddinggemma2/report.json),
[predictions](../data/phase1/eval/embeddinggemma2/predictions.json),
[input manifest](../data/phase1/eval/embeddinggemma2/manifest.json), and
[evaluation script](../scripts/evaluate_embeddinggemma2.py). Large artifacts are
local/ignored; these links are intended for the local checkout.

Important qualifications:

- Of the 37 Salok spans, 33 had only two candidate lines when the shabad was
  supplied; the other four had four candidates. Kahe had eight. Report candidate
  counts and chance baselines; the pooled known-shabad score overstates the
  evidence for difficult line discrimination. Top-3 is trivial with two choices.
- These are offline clips with supplied boundaries, not live identification.
  Existing manual labels were not independently re-audited for this experiment.
- Historical SURT results on the same 21 Kahe spans were 42.9% full-corpus and
  90.5% known-shabad. They were not rerun with identical runtime/corpus settings,
  so treat them as a warning against premature replacement, not a controlled win.
- Silence/noise returned similarities around 0.745. Cosine similarity is not a
  confidence probability, and no real unknown-audio acceptance benchmark exists.
- Full-line indexing was tested; a phrase index was not. Caption scores measure
  agreement with imperfect labels, not verified accuracy.

### Usable data inventory

Measured using `build_retrieval_evaluation_manifest` on
`data/phase1/recordings/manifest.jsonl` with `require_video_id=False`:

| Source | Usable line spans | Labeled span hours | Distinct lines | Independent sources |
| --- | ---: | ---: | ---: | --- |
| Imported canonical caption dataset | 1,507 | 2.66 | 519 | 17 video IDs, 143 shabads |
| Kahe manual-local | 21 | 0.067 | 6 | 1 recording |
| Salok manual-local | 37 | 0.153 | 30 | 1 recording |

The local manual total is approximately **13.2 minutes**. These counts describe
usable rows in the current retrieval manifest, not all downloaded bytes or all
teacher proposals elsewhere in the repository. Clip-level recording entries
must not be counted as independent performances. Hours are summed labeled span
durations; audit overlap before calling them unique audio hours.

Teacher-reviewed/accepted does not necessarily mean human-reviewed: some review
logs explicitly record autonomous transcription-based decisions. Preserve that
provenance. The manifest builder's `gold_*` field names do not establish gold
quality. Audit the existing silver labels before assigning training weights.

## 2. What Counts as Success

Measure three separate tasks:

1. **Shabad acquisition:** audio searches the complete corpus and finds candidate
   shabads. Aggregate line/phrase evidence into shabads, then narrow the search.
2. **Exact-line identification:** rank lines within acquired shabads. Also report
   the diagnostic version where the correct shabad is supplied independently.
3. **Live tracking:** select the current line from past/current audio only;
   handle repeats, transitions, non-lexical passages, and uncertainty.

The primary product metric is end-to-end exact-line top-1, not merely the right
shabad or a correct line somewhere in the top three. Test the full 60,555-line
catalogue even when the labeled training set covers only a small subset.

Report strict location-ID accuracy and canonical-text-equivalent accuracy
separately. Identical words can occur at multiple canonical positions, and a
partial repeated phrase can be genuinely ambiguous. Do not claim audio alone
can always resolve that ambiguity; use history or wait for distinguishing words.
Canonical selection prevents invented text, not confident selection of a wrong
canonical line. Humming/non-lexical audio is a separate subset, not guaranteed
exact-text evidence.

**Proposed eventual release targets, for a declared source domain:** at least
90% end-to-end top-1 and 95% known-shabad top-1 on identifiable lexical spans;
at least 98% precision among accepted predictions at at least 80% coverage;
at most 2% false acceptance on real unknown/non-lexical audio. Publish
uncertainty intervals, counts, and category results. These are targets, not
claims that a given number of hours will achieve them. A Golden Temple result
does not establish gurudwara-room or all-performer accuracy.

## 3. How Much Data to Collect

Use measured learning curves, not model parameter count or compressed file size,
to answer this. Google's tutorial establishes a multimodal fine-tuning path but
does not establish a Gurbani data requirement. Its worked demonstration uses
three text/image triplets, not sung Punjabi. [Google fine-tuning guide](https://ai.google.dev/gemma/docs/embeddinggemma/fine-tuning-multimodal-embeddinggemma-with-sentence-transformers).

**Proposed training-data checkpoints, excluding validation/test reserves:**

| Checkpoint | Usable reviewed lexical audio | Approximate line occurrences at 12 seconds each | Coverage target | Purpose |
| --- | ---: | ---: | --- | --- |
| Mechanics check | 16-32 clean spans | 16-32 | At least 8 distinct lines | Verify gradients, loss, and save/reload; not generalization |
| Small pilot | 1-2 hours | 300-600 | 50-100 lines, 10-20 shabads | Does adaptation transfer to a different performance? |
| First serious experiment | 5-10 hours | 1,500-3,000 | 150-300 lines, roughly 25-50 shabads | Measure whether more data is buying useful line accuracy |
| Expansion, only if justified | 20-50 hours | 6,000-15,000 | 500-1,500 lines, broader performers and environments | Address measured generalization gaps |

These counts are approximate: sustained/repeated lines can be much longer than
12 seconds. Count unique audio duration, occurrences, canonical lines, and
independent performances separately. Many overlapping crops are augmentation,
not more independent data. Seek 3-5 independent performances per selected line
where possible, and several different performers/dates rather than only many
repetitions of one recording. For the 5-10 hour experiment, target at least
20 independent sessions and 10 performer groups if available; document gaps.

Keep paath, sung kirtan, reverberant room audio, and same-phone speaker capture
separate in reporting. Sung audio must be a substantial majority of the pilot
used to judge singing. Reserve real instrumental/alaap/silence and unrelated
speech as a separate unknown collection, initially 10-20% additional duration;
do not count it toward lexical hours.

For the first credible benchmark, separately reserve at least 300 reviewed
lexical test spans from 10 independent sessions, plus development sessions.
Grow toward 1,000 test spans from 20+ sessions and at least 300 real unknown
intervals before making strong low-error claims. Even zero errors among 300
independent trials only bounds the error rate at roughly 1% with 95% confidence;
correlation within a performance reduces the effective evidence.

Build nested training subsets at 0.5, 1, 2, 5, and 10 usable hours; keep the
development set fixed and run three seeds. Choose sample sizes/checkpoints on
development results, leaving the locked final test out of that loop. If doubling
data adds less than two percentage points twice, inspect label noise, text
separability, and failure categories before collecting more of the same audio.

For planning only: 30 minutes/day at 50% usable-label yield gives 15 usable
minutes/day, or 20-40 days for 5-10 training hours, plus evaluation reserves.
Measure actual yield and correction time during the first three sessions.
Curating existing recordings and caption proposals can reduce new collection.

## 4. Parked iPhone Collector Design

Historical proposal only. Do not implement this section unless the user reopens
the app direction; use the YouTube bulk plan for current data acquisition.

### Supported sources and feasibility gate

The user wants both external speakers/live gurudwara audio and audio playing
through the same iPhone's speaker from YouTube/YouTube Music.

| Source | Collection approach | What must be proven |
| --- | --- | --- |
| Gurudwara, TV, separate speaker/device | Microphone captures the environment | Music intelligibility, room noise, interruptions, synchronization |
| YouTube/YouTube Music on the same iPhone | Experiment with concurrent playback and acoustic microphone capture | Other app keeps playing, correct speaker/mic route, useful captured music |
| Optional file playback inside Khoji | Label original file using its playback clock | Seeks, pauses, and playback rate map correctly to the original file |

Apple supports mixing with `playAndRecord`, but this is not access to another
app's digital audio stream. Do not implement or promise arbitrary YouTube
loopback capture. Same-phone acoustic capture may be degraded by routing or
voice processing; headphones remove the intended speaker-to-microphone path.
Background playback must also be allowed by the source app/account/content.
[Apple mixing](https://developer.apple.com/documentation/avfaudio/avaudiosession/categoryoptions-swift.struct/mixwithothers),
[YouTube background playback](https://support.google.com/youtube/answer/6308116?hl=en),
[YouTube Music background playback](https://support.google.com/youtubemusic/answer/6313552?hl=en).

Test both source apps on the user's physical iPhone before promising this mode.
If concurrent acoustic capture fails, offer external playback or an authorized
import played inside Khoji; do not hide the limitation. Do not use app metadata
as an assumed, synchronized YouTube playback clock.

### Minimal daily workflow

1. Tap Start once. Recording stays active during that explicit session, including
   supported background/lock periods. Show recording/interruption state and a
   clear Stop action; no invisible 24/7 recording or force-quit guarantee.
2. Search/open the shabad using the canonical reader. Search and browsing pause
   label assignment, not audio capture.
3. Enter follow mode. **The topmost fully visible, pinned line is the candidate
   being sung.** Scroll to follow the performance; snapping gives one clear
   active line. Record candidate-crossing and settled events. Ignore transient
   lines crossed by a fling and programmatic auto-scroll as confirmations.
4. Provide Undo and a single unknown/instrumental action. Staying on a repeated
   line requires no extra tap; optional repeat marking is only needed to split
   occurrences. Do not force next-line ordering.
5. On leaving/locking, continue audio where supported but mark label observation
   inactive. On return, reconfirm the current line. Do not extend the last
   visible line over an unobserved interval or infer the whole shabad from one
   initial selection. Retrospective labels require playback confirmation.
6. At session end, offer a short review queue of transitions, ambiguous spans,
   and a random sample. Save offline, upload later, and open the same recording
   with its derived labels in the existing labeler.

No per-line start/end typing. The daily action is primarily following the
reader. Accurate evaluation labels still require some focused review; the app
reduces that effort rather than making the timing uncertainty disappear.

### Timing, storage, and label confidence

- Use Expo React Native for the reader and a development build on real hardware.
  Investigate `expo-audio` first; use a small Swift recording/timing module if its
  exposed timing or background events cannot meet the measured requirements.
  [Expo audio](https://docs.expo.dev/versions/latest/sdk/audio/).
- Relate events to the audio sample timeline using native monotonic clock
  anchors. Wallclock and JS callback receipt time alone are insufficient.
  Preserve sample rate, actual frame counts, route changes, gaps, and restarts.
  [Apple audio time](https://developer.apple.com/documentation/avfaudio/avaudiotime).
- Record durable finalized chunks and an append-only event log. Start by testing
  30-60 second file chunks; these are storage units, not recognition windows or
  musical boundaries. Measure rotation gaps instead of assuming gapless restart.
  Keep original capture; derive model-format 16 kHz mono audio server-side.
- Use session/event UUIDs, checksums, and retry-safe uploads; corrections append
  revisions. Keep audio private/ignored and allow session deletion. Collect only
  where recording is permitted and avoid unrelated conversations.
- Distinguish `scroll_weak`, `human_line_confirmed`, `human_boundary_reviewed`,
  `caption_teacher`, and `model_proposal`. Promotion requires an explicit audit
  record; a machine agreement does not become human gold.
- A scroll event can be early or late. Review 30-50 transitions per initial
  capture mode to estimate that error, including fast and slow passages. Keep
  per-boundary uncertainty intervals rather than a universal fixed lag.
- If boundary i lies in [L_i, U_i] and the next in [L_next, U_next], the
  conservative interior is [U_i, L_next]. Use it only if nonempty and lexical
  content is confirmed. Do not infer every dwell interval contains sung words.
  Unattended follow-mode dwell remains weak until checked.
- Preserve interrupted, search, browsing, unknown, and non-lexical intervals.
  They are not mislabeled training lines. Exact word timings are out of scope
  for this first collector.

Full platform evidence and test caveats:
[iPhone collection research](ios_label_collection_research.md).

## 5. Building Positives and Negatives

### Positives

The basic pair is `(audio interval, canonical Gurmukhi line)`. A fully reviewed
line occurrence is preferred. A partial interval is a positive for the source
line only when the heard evidence supports it; line ID alone does not prove
that every word of the line was sung in that interval.

- Preserve several performances of the same line as positives, not negatives.
- Include long/slow, repeated, and short partial variants; mask ambiguous shared
  phrases. Compare complete-line and partial-line performance separately.
- Use bounded gain/noise/reverberation augmentations on training audio only;
  preserve the label and account for any timing transform. Add no synthetic
  content to gold validation/test. Start without aggressive pitch/tempo changes.
- Group exact normalized-text duplicates for loss masking, retaining all
  canonical IDs for contextual resolution. Normalization must not erase real
  Gurmukhi distinctions.
- Where phrase words are explicitly reviewed, pair that crop with that canonical
  phrase and retain its parent line. Without that review, optional phrase-bag
  training is weak supervision, not word-level ground truth.

### Negative curriculum

Most negatives are **wrong canonical text paired with the same audio**, not
separately recorded wrong utterances. They can be generated automatically from
the full corpus, then screened for ambiguity. Start with easier/random and
same-shabad negatives; add semi-hard and mined mistakes after clean fitting.

Initial budget: up to eight explicit negatives per usable positive, plus valid
in-batch negatives. Deduplicate; backfill with valid random negatives when a
category has too few candidates. This count is a starting hyperparameter.

| Count | Negative type | Intended distinction |
| ---: | --- | --- |
| 2 | Different lines in the same shabad, including neighbors/refrain when genuinely wrong | Exact line rather than shabad/theme |
| 2 | Other lines sharing words or Gurmukhi unit n-grams, including one-word/order differences | Fine textual distinctions |
| 2 | Highest-scoring verified wrong lines retrieved for training audio | The model's actual confusions |
| 2 | Diverse random corpus lines | Preserve broad retrieval discrimination |

Existing code in
[`canonical_retrieval_targets.py`](../src/khoji/canonical_retrieval_targets.py)
already supplies same-shabad, nearby, refrain, unit-overlap, and random candidate
categories. Extend it rather than start another target generator. Its current
ID-level exclusions are not sufficient for duplicate-text/partial-phrase masks.
Unit overlap is an orthographic heuristic, not a verified phonetic distance.

Critical rules:

- Never make an identical canonical text at another location a negative.
- If two lines share all the words actually audible, mask that pair or retain a
  set-valued target; do not teach arbitrary distinctions from unheard words.
- Re-check very high-scoring wrong candidates: they may reveal a bad label or a
  second line inside the crop. Most difficult is not automatically most useful.
- Mine with training audio only. All canonical text can remain searchable, but
  no held-out audio, judgments, or test failures may influence training mining.
- Cap examples per recording/line and mix sessions in batches. With suitable
  masks, same-performer different-line examples discourage recording shortcuts;
  different-performer same-line positives discourage voice identity shortcuts.
- Unknown/alaap has no correct canonical line. Use it for rejection calibration
  or a separate unknown head, not a forced positive in the ranking objective.

Sentence Transformers documents score/rank/margin filters for reducing false
negatives. Apply those principles to **audio-to-text** scores through our own
adapter; the text-oriented helper is not automatically a valid multimodal
miner. No similarity filter substitutes for an ambiguity audit.
[Hard-negative API](https://sbert.net/docs/package_reference/util/hard_negatives.html).

## 6. Fine-Tuning Sequence

### A. Verify the task and machinery

Re-audit a small existing subset; inspect text-neighbor confusion and the
tokenizer's Gurmukhi coverage/collisions before training. Do not train a new
tokenizer by default. Correct lines must be distinguishable at input and loss
level. Check raw waveforms, time offsets, and audio duration: a loader previously
defaulted to 30-second truncation, which the frozen evaluator explicitly disables.

Fit 16-32 clean examples with at least eight different lines and valid negatives.
Require finite, nonzero intended gradients, at least 95% training top-1, and
identical ranks after save/reload. This is a pipeline check only. Keep an
untouched recording beside it to expose memorization immediately.

### B. Cheap learned baseline

Freeze EmbeddingGemma 2 completely; train a small audio-side projection on its
cached audio vectors into the frozen canonical text space. Compare a linear
projection and a small nonlinear projection against the unchanged model.
This tests whether inexpensive space correction helps. It cannot recover
phonetic information already discarded by pooled features.

### C. Parameter-efficient acoustic adaptation

Test adapters/LoRA in supported audio-path modules, initially leaving the text
path and shared backbone frozen. Enumerate actual trainable parameters and
verify gradients; compatibility with this checkpoint is a preflight test, not
an assumption. If adapter injection is unsupported, use a supported projection
or selectively unfreeze a small audio block rather than silently full-fine-tune.

If audio-only adaptation plateaus, run a separate limited shared-backbone
adaptation. Shared changes affect text embeddings too: re-embed the entire
corpus, invalidate stale caches, and bind each index to its checkpoint,
normalization, pooling, and configuration. Never mix vector spaces.

Use bfloat16 or float32, not float16; keep vision disabled and English task
prompts absent. Google's documented trainer supports audio waveform columns,
but its example is not a validated Khoji audio-training recipe.
[Google fine-tuning guide](https://ai.google.dev/gemma/docs/embeddinggemma/fine-tuning-multimodal-embeddinggemma-with-sentence-transformers).

### D. Objective and label-noise controls

Use audio-to-text contrastive ranking with multiple-positive/false-negative
masks. Pull audio toward its valid canonical targets and away from the valid
negative set. An optional small supervised audio-to-audio term can cluster
different performances of one line, but only after the main objective works.
Supervised contrastive learning supports multiple same-class positives; its
original image results do not predict Gurbani accuracy.
[Original SupCon paper](https://arxiv.org/abs/2004.11362).

Standard MultipleNegativesRankingLoss assumes other batch pairs are suitable
negatives. A no-duplicate sampler alone does not solve equivalent IDs, partial
phrase ambiguity, or several performances of one line. Use an explicitly
masked/multi-positive objective or a demonstrably safe batch construction.
If increasing the contrastive pool, consider cached losses: ordinary gradient
accumulation does not itself create a larger simultaneous negative pool.
[Sentence Transformers losses](https://sbert.net/docs/package_reference/sentence_transformer/losses.html).

Compare reviewed-only training with reviewed plus conservatively weighted weak
labels. Tune the weighting on development data, not test. Limit dominant source
and line contributions. Never let model predictions promote their own labels
into gold. Keep recognition content exclusively canonical Gurmukhi/audio.

### E. Temporal behavior after retrieval proves useful

A single pooled embedding of five minutes cannot identify which line is current
at every instant. Long input capacity is not temporal supervision.
[EmbeddingGemma 2 model card](https://ai.google.dev/gemma/docs/embeddinggemma/model_card_2).

Retain shabad-first retrieval plus a causal line/state tracker. Evaluate growing
evidence and multiple recent context lengths without requiring a song to obey
fixed clip boundaries. Score acquisition, steady tracking, repeats, recovery,
and unknown independently. A learned boundary/state head can follow once
reviewed transitions exist. CTC/phonetic alignment remains a later experiment;
do not turn a line ID into a fictional complete word sequence when the singer
reorders, omits, or repeats words. No word/phoneme annotation is required to
start line-level contrastive training.

## 7. Split, Evaluate, and Try to Disprove Improvement

Split before segmentation, cropping, augmentation, or mining. Group by original
performance/video, including reuploads and phone re-recordings of the same
source. Prefer date/performer holdouts as well. Use source IDs, checksums, and
audio duplicate checks; matching filenames alone is inadequate.

Use roughly 70/15/15 training/development/test by grouped source when diversity
permits, adjusted for explicit reserves and without splitting a source to hit
percentages. Preserve the existing held-out split until an audited versioned
replacement is approved. Already-inspected test examples are regression
examples, not a fresh final oracle.

Report separate test slices for:

- New performances of lines present in training.
- Lines/shabads whose audio was absent from training, including canonical-text
  equivalence checks. Their text is allowed in the retrieval catalogue; say
  explicitly whether it appeared as a training negative.
- Same-phone speaker capture, external speakers, and real room recordings.
- Singing versus paath; partial/repeated phrases; difficult same-shabad choices.
- Real unknown/non-lexical audio and intentionally ambiguous canonical repeats.

Freeze a reviewed hard-negative challenge set as a diagnostic, but always run
full-corpus retrieval too. Eight-choice test accuracy is not corpus accuracy.
Report top-1/3 line, top-1/5 shabad, known-shabad top-1 by candidate-count band,
strict/equivalent-text scores, per-recording/line macro averages, and confidence
intervals grouped by recording. Calibrate acceptance on development audio;
report precision/coverage and false acceptance on untouched test audio.

Compare frozen embeddings, learned projection, adapted model, and a rerun of
the incumbent recognizer using identical audio, corpus, and scoring. Training
accuracy, lower loss, and success on newly created synthetic tests are not
completion evidence. Run shuffled-label and source/performer-shortcut checks
when results look unexpectedly strong.

For live evaluation, replay continuous held-out recordings causally. Supplied
line boundaries are an upper-bound diagnostic only. Measure time to first
correct stable line, boundary error, wrong-line dwell, switches per minute,
unknown behavior, and p50/p95 total latency. A scorer must not use future audio.

## 8. Vertically Testable Execution Order

Each checkpoint produces a usable artifact and evidence before expansion.

| Phase | Deliverable | Independent check / exit gate |
| --- | --- | --- |
| 0. Audit and freeze | Versioned data inventory, reviewed seed set, grouped splits, baseline report | Human-listened seed cases; reproduce frozen ranks; no source overlap; identify silver versus human labels |
| 1. YouTube evidence pilot | Source-balanced captions, blind audio evidence, canonical candidates, and audit packets | Independent acoustic audit; subscription text/image reviews never certify audio; measure current teacher failures |
| 2. Line-label export | Conservative single-line/phrase interiors from existing SGPC recordings, loaded in the existing labeler | Calibrated precision/coverage; correct source scope; no multi-line clip forced to one line; independent timing checks |
| 3. Training pilot | 1-2 usable reviewed hours; projection and supported acoustic-adapter experiments | Tiny-fit check passes; leakage audit passes; held-out source results and all failures are reported, not only training loss |
| 4. Data sufficiency experiment | 5-10 usable hours and nested learning curves | Proposed investment gate: at least +10 absolute points over frozen full-corpus line top-1, positive recording-bootstrap improvement interval, and improvement over projection/incumbent before replacement |
| 5. Causal reader trial | Adapted retrieval plus state tracker and calibrated unknown behavior | Untouched continuous future recordings; release-target metrics from section 2 and temporal error/latency report; real-device user acceptance |

Current acquisition gates are in the YouTube bulk plan. Caption offsets and
interpolated token times are not an acoustic timing oracle; use independently
reviewed boundaries or conservative checked interiors. Native-device collection
tests are parked with section 4 and do not block this training track.

### Durable execution and boundaries

Implementation requires a subsequent request. This planning task does not start
training, install an iPhone app, rent compute, change the live server, or publish
anything. Keep source audio, identities, caches, and model weights outside Git;
checkpoints/manifests/reports use versioned local paths with hashes.

For each future run, record code revision/dirty diff, dataset and split hashes,
model revision, trainable modules, seed, optimizer, negative-mining version,
label-tier mixture, and checkpoint/index signature. Save optimizer/scheduler/RNG
state for resumable training. Append checkpoint outcomes and falsification
results to an evidence ledger; do not overwrite the frozen baseline. Resume only
when hashes/configuration match, otherwise create a new run ID.

Before any future `/goal`, turn the selected phase into an approved Goal Eval
Contract with the objective, baseline, matrix above, anti-cheat checks,
execution boundaries, resume ledger, falsification pass, and completion gate.
At least one completion oracle must be independent: reviewed real audio,
physical-device evidence, or reproducible comparison with the existing baseline.
Missing device/human verification is an explicit remaining limitation, not a pass.

**Next implementation scope:** a small blind local-audio teacher pilot and
conservative line segmentation of the existing YouTube evidence, with independent
quality checks. The bulk plan records the completed inventory audit and exact
next checkpoints. Do not buy a large training run before establishing label
quality and model improvement.
