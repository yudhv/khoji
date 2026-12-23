# Gurbani-Constrained Audio Alignment Plan

## Current Experiment and Collection Plan

Direction update, 2026-10-09: native iPhone collection is dropped. Use the
[YouTube-first bulk labeling plan](youtube_bulk_labeling_plan.md) for the active
data track: reuse downloaded SGPC audio/captions, audit existing teacher evidence,
and produce acoustically checked canonical line spans. Subscription-backed text
review is useful but is not direct listening; the tested audio attachment path
was unsupported. Model-generated labels remain distinct from human gold.

As of 2026-10-08, the frozen EmbeddingGemma 2 audio/text experiment has completed;
fine-tuning and native iPhone collection have not. The next proposed sequence,
measured retrieval-manifest inventory, exact-line evaluation gates, and positive/negative
sampling design are in the
[fine-tuning and collection plan](embeddinggemma2_finetuning_and_collection_plan.md).
It preserves this document's Gurmukhi-only, shabad-first architecture. Its current
baseline evidence supersedes earlier estimates of usable training-data volume.
The YouTube plan additionally inventories a separate 51-hour teacher-evidence
pool; that pool is not yet a verified exact-line training set.

## Purpose

Build the next Khoji model track around a Gurmukhi-only, canonical Guru Granth Sahib
position tracker. This replaces the current transcript-first ASR baseline with a system
that learns how sung or recited Gurbani audio maps onto fixed canonical text positions.

The desired behavior is:

```text
Punjabi/Gurbani audio
-> canonical Gurmukhi text positions
-> current shabad and current line
```

The recognizer must not depend on English transliteration, English translation, or a
free-form language-model decoder.

## Core Thesis

Khoji should not ask a general ASR model, "what sentence did I hear?"

Khoji should ask:

```text
Given this finite canonical Gurbani corpus, where is this audio most likely located?
```

That means the neural model should estimate evidence, and a canonical graph should
enforce truth.

```text
audio/text encoders give probabilities and similarities
canonical SGGS graph constrains valid positions
sequence tracker decides current line, repeat, wait, or non-lexical state
```

## Hard Constraints

- Use Gurmukhi/Unicode Punjabi text in the recognition path.
- Do not use English translations in the recognition path.
- Do not use English transliteration in the recognition path.
- Do not use an open-ended text generator as the final recognizer.
- Preserve the canonical corpus as the source of truth.
- Optimize for a small, high-quality labeled dataset: initially a few dozen recordings.
- Allow precise human labels, but avoid requiring phoneme labels unless later evidence
  shows they are necessary.

## No-Hallucination Contract

The model is allowed to estimate evidence. It is not allowed to invent text.

Allowed model outputs:

```text
audio embedding
frame-level scores over Khoji Gurmukhi unit IDs
state scores such as line, repeat, wait, non_lexical, silence
boundary scores such as line_start or line_complete
```

Disallowed final recognizer outputs:

```text
free-form Gurmukhi sentences
English transliteration
English translation
open-ended decoder text
```

The public output must be selected from canonical graph nodes:

```text
shabad_id
line_id
word_range or unit_range when available
state
confidence
```

If the graph cannot produce a confident path, Khoji should say `wait`,
`uncertain`, or `non_lexical` instead of forcing a false line.

## Target Architecture

```text
Canonical Gurmukhi corpus
-> normalized line/word/unit representation
-> canonical shabad graph

Audio span
-> audio encoder
-> audio embedding and/or frame-level unit probabilities

Canonical Gurmukhi span
-> deterministic Gurmukhi line/phrase index
-> optional learned Gurmukhi text embedding

Audio/text retrieval
-> candidate shabad/line/phrase

Constrained alignment
-> path through canonical shabad graph

Sequence tracker
-> current shabad, current line, confidence, wait/repeat/alaap state
```

There are two complementary model paths:

1. Multimodal retrieval:

```text
audio span embedding <-> Gurmukhi line/phrase embedding
```

This finds likely candidate shabads, lines, and phrases.

2. Deterministic canonical indexing:

```text
Gurmukhi phrase or unit evidence -> exact candidate lines and phrase ranges
```

This should come before a learned text encoder. Exact canonical text search, word-unit
matching, and akhar/unit matching are easier to debug and harder to overfit.

3. Constrained alignment:

```text
audio frames -> canonical Gurmukhi unit/posterior evidence -> path in shabad graph
```

This stabilizes exact position, repeats, and boundaries.

## Why The Canonical Graph Still Matters

Even if we label small units such as words or phonetic-ish Gurmukhi units, the graph
remains useful. The graph is not a workaround; it is the map of the fixed text.

The model may hear evidence for a word or unit. The graph answers:

- Is that unit plausible at this position?
- Is it a continuation of the current line?
- Is it a repeated phrase?
- Is it the rahao line returning?
- Is there enough evidence to move forward?
- Should the system wait because the phrase has not resolved?
- Should the system mark the current audio as non-lexical/alaap?

Without the graph, the model has to learn the entire structure of SGGS and all repeat
behavior from a tiny dataset. With the graph, the model can focus on acoustic evidence.

## Canonical Representation

Create a new compiled corpus artifact separate from the current UI/retrieval export:

```text
data/derived/sggs_gurmukhi_units.jsonl
```

This artifact is the first hard gate. The current Shabad OS export used by Khoji has
Gurbani text in a Shabad OS/font-style encoding such as:

```text
kwhy ry; bn Kojn jweI ]
```

That is useful as source material, but it is not the model-facing representation.
Before tokenization or model training, the compiler must produce Unicode Gurmukhi:

```text
ਕਾਹੇ ਰੇ ਬਨ ਖੋਜਨ ਜਾਈ ॥
```

The original source string may be retained for traceability, but model-facing fields
must be Unicode Gurmukhi or integer unit IDs derived from Unicode Gurmukhi.

Each record should contain:

```json
{
  "shabad_id": "...",
  "line_id": "...",
  "line_order": 3,
  "section": "Rahao",
  "is_refrain": true,
  "source_gurmukhi": "...",
  "source_gurmukhi_encoding": "shabados_legacy",
  "gurmukhi": "...",
  "normalized_gurmukhi": "...",
  "word_units": ["..."],
  "akhar_units": ["..."],
  "sub_akhar_units": ["..."],
  "unit_ids": [101, 202, 303]
}
```

### Normalization Rules

The exact rules need tests and review, but the first pass should:

- Preserve canonical Gurmukhi content.
- Convert the Shabad OS source text to Unicode Gurmukhi before any model-facing
  tokenization.
- Normalize Unicode form consistently.
- Remove or separately represent punctuation and line-ending markers.
- Preserve word boundaries.
- Preserve line order.
- Preserve section metadata such as rahao and sirlekh.
- Avoid English transliteration entirely.
- Emit stable integer unit IDs for runtime model use.

### Unit Levels

Start with three levels:

1. Line units:

```text
line_id
```

Useful for coarse retrieval and evaluation.

2. Word units:

```text
Gurmukhi words from the canonical line
```

Useful for human labels and repeat handling.

3. Akhar or orthographic syllable units:

```text
base consonant/vowel cluster plus signs/marks
```

Useful for CTC/alignment later, especially for stretched sung words.

Do not block the first usable pipeline on perfect akhar segmentation. A tested
Unicode conversion plus word-level pipeline is more useful than an overdesigned unit
compiler. Akhar units should be added with tests once word-level labeling and graph
replay are working.

## Labeling Strategy

The label format should allow progressively richer labels.

### Required Labels

For each recording:

```text
recording_id
audio_path
shabad_id
```

For each sung/recited span:

```text
start_s
end_s
line_id
state
```

Where `state` is one of:

```text
line
repeat
non_lexical
silence
uncertain
```

### Optional High-Value Labels

Add these only where easy:

```text
start_s
end_s
line_id
word_start_index
word_end_index
phrase_note
```

This allows labels like:

```text
line 3, words 1-3 repeated
line 3, words 4-6
non_lexical/alaap
```

This is likely a better use of human labeling time than trying to label every phoneme.

## Human-Effort Reduction Strategy

The main scarce resource is human labeling attention, not model parameters. The plan
should reduce labeling effort through active learning and correction loops before
considering reinforcement learning.

### Active Learning Queue

After the first corpus, graph, and replay tools exist, Khoji should rank unlabeled
audio spans by how useful they are to label next.

High-priority spans:

- high uncertainty over line/state
- disagreement between audio retrieval, graph decoder, and boundary model
- likely line boundary
- likely repeat or rahao return
- possible `non_lexical` / alaap
- rare shabad/line/state examples
- confident shabad but uncertain line or word range

The labeler should show these as short tasks instead of asking for full-recording
annotation every time.

### Correction-Based Labeling

The model should propose a label:

```text
line_id
state
start_s
end_s
optional word_start_index / word_end_index
```

The human should be able to:

- accept the proposal
- nudge start/end
- change line
- change state
- adjust word range
- mark uncertain

Each correction becomes training data. This should be the default labeling loop once
the first deterministic replay baseline exists.

### High-Confidence Pseudo-Labels

For diverse unlabeled audio, Khoji can auto-label only spans that pass strict checks:

- graph-valid path
- high confidence
- low disagreement across model heads
- stable prediction across overlapping windows
- not near a boundary unless boundary confidence is high

Pseudo-labels should be stored separately from human labels and should never overwrite
human labels.

### Reinforcement Learning Scope

Reinforcement learning is not the first tool for the audio encoder. It is too
sample-inefficient for the scarce-data acoustic problem.

RL-like methods are useful later for the tracker policy:

```text
wait
stay_on_line
advance_to_next_line
repeat_phrase
return_to_rahao
mark_non_lexical
mark_uncertain
```

Use offline policy learning or reward-tuned transition penalties from labeled replay
episodes. Do not let an RL policy generate text. Its action space must stay inside the
canonical graph.

## Phase 0: Corpus Compiler

Goal:

```text
Compile Shabad OS SGGS text into a Gurmukhi-only canonical unit corpus.
```

Implementation:

- Load SGGS corpus.
- Ensure each line has Unicode Gurmukhi text.
- Normalize Gurmukhi.
- Tokenize into word units.
- Add an initial akhar/unit tokenizer.
- Emit JSONL.
- Add tests for known shabads, including "Kahe Re Ban Khojan Jaai".

Acceptance:

- No transliteration fields are used by this artifact.
- No translation fields are used by this artifact.
- Every model-facing text field is Gurmukhi/Unicode or structural metadata.
- Known lines round-trip from corpus to units.

## Phase 1: Canonical Shabad Graph And Deterministic Index

Goal:

```text
Represent each shabad as an allowed path through canonical Unicode Gurmukhi units,
and build deterministic lookup over lines, word ranges, and unit ranges.
```

Why this moves earlier:

The graph shapes labels, evaluation, repeat handling, rahao returns, and the final
no-hallucination contract. It should exist before learned audio/text models.

Graph states:

```text
line_start(line_id)
line_continue(line_id)
line_end(line_id)
repeat_phrase(line_id, word_range)
rahao_return(line_id)
non_lexical
silence
uncertain
wait
```

Allowed transitions:

- same line continuation
- next line
- repeat current line or phrase
- rahao repeat
- limited backward phrase repeat
- non_lexical -> previous plausible line
- silence -> wait or previous plausible line
- wait -> same state

Deterministic indexes:

- exact Unicode Gurmukhi line lookup
- word-range lookup inside a line
- phrase lookup across all SGGS lines
- initial akhar/unit lookup where available

Acceptance:

- Given a sequence of known labels, the graph can represent the path.
- Impossible jumps are rejected or heavily penalized.
- Repeated phrase labels are represented without duplicating canonical text.
- Exact Unicode Gurmukhi line text retrieves the correct line.
- Gurmukhi phrase text retrieves the containing line and word range.
- No English/transliteration is used.

## Phase 2: Labeler Upgrade For Small Units

Goal:

```text
Let a human label line spans, repeated phrase spans, and non-lexical spans quickly.
```

Implementation:

- Keep current line-click labeling.
- Add optional phrase/word-range labeling inside the selected line.
- Add state buttons: line, repeat, non-lexical, silence, uncertain.
- Add quick keyboard shortcuts.
- Export labels as JSONL or TSV with stable schema.
- Drive line/word choices from the canonical Unicode Gurmukhi graph.
- Show source audio, current segment, previous segment, and next plausible graph
  states to reduce labeling friction.
- Support model-proposed labels with one-click accept/correct workflows.
- Support an active-learning task queue of short high-value spans.

Status as of 2026-05-28:

- Implemented the first pilot-labeling slice: label states, optional repeat
  word ranges, and canonical Unicode Gurmukhi line/word choices in the labeler.
- Label TSV rows now carry `state`, `word_start_index`, `word_end_index`, and
  `phrase_note` while preserving existing line-click behavior.
- The labeler now displays and saves canonical Unicode Gurmukhi text/word units
  from the canonical graph/index path instead of using legacy Shabad OS text as
  the labeling surface.
- This is enough to begin 1-3 pilot recordings and learn workflow friction.
  Before larger-scale labeling, finish keyboard shortcuts, graph replay
  validation, next-plausible-state guidance, JSONL export if needed, and
  proposal/correction workflows.

Acceptance:

- A full recording can be labeled at line level.
- Repeated phrases can be represented without inventing new text.
- Alaap/non-lexical sections can be marked explicitly.
- Labels do not depend on transliteration.
- Labels can be replayed through the canonical graph without invalid transitions,
  except when explicitly marked `uncertain`.
- The human can correct a proposed span faster than labeling the same span from
  scratch.

## Phase 3: Deterministic Replay Baseline

Goal:

```text
Prove the corpus, graph, and labels work before training any learned model.
```

Implementation:

- Replay labeled recordings from their label files.
- Use the graph to compute the current expected line/state at every timestamp.
- Compare fixed-window guesses, graph-only progression, and oracle labels.
- Add report output for boundary timing and transition errors.
- Generate candidate active-learning spans from graph ambiguity, boundary locations,
  repeated phrases, and uncertain labels.

Acceptance:

- A labeled recording can be replayed end-to-end.
- The report catches impossible labels and invalid transitions.
- The report separates line, repeat, non_lexical, silence, and uncertain spans.
- No model training is required for this baseline.
- The report can produce a ranked list of spans worth labeling or reviewing next.

## Phase 4: Audio Encoder Retrieval Baseline

Goal:

```text
Map labeled audio spans to canonical Gurmukhi line/phrase candidates without
free-form transcription.
```

Implementation:

- Start with a pretrained audio encoder as frozen features.
- Train only a small projection or classification head first.
- Use positive pairs:
  - audio span and matching Gurmukhi line
  - audio span and matching phrase when phrase labels exist
- Use negative pairs:
  - other lines in same shabad
  - similar lines from other shabads
  - random SGGS lines
- Include `non_lexical` as a separate state rather than forcing a line match.
- Start with deterministic Gurmukhi text embeddings from the canonical units.
- Add a learned Gurmukhi text encoder only if deterministic unit embeddings are the
  bottleneck.
- Run the baseline over unlabeled audio to generate active-learning candidates and
  high-confidence pseudo-labels.
- Keep pseudo-labels in a separate artifact with provenance and confidence metadata.

Acceptance:

- On held-out spans from labeled recordings, correct line is top-k.
- Results are reported separately for:
  - paath/monotonic recitation
  - sung kirtan
  - repeated phrase
  - non-lexical/alaap
- Active-learning selection improves label yield over random span selection.
- High-confidence pseudo-label precision is measured against a reviewed subset.

Status as of 2026-05-31:

- Added a tiny sanity-check baseline at `scripts/train_tiny_audio_retrieval.py`.
- The baseline uses audio-only log-mel summary features plus a nearest-centroid
  classifier over canonical `shabad_id` and `line_id` labels.
- It does not use transliteration, English, translation, or generated text.
- On the first imported shard of `gurbani-kirtan-yt-captions-300h-canonical`,
  it found 470 usable silver-labeled examples across 44 shabads, 156 lines, and
  5 videos.
- Random stratified clip-split results:
  - shabad: top-1 `0.598`, top-3 `0.786`, top-5 `0.846`
  - line: top-1 `0.342`, top-3 `0.592`, top-5 `0.692`
- This is not evidence of generalization. Only 1 line class and 1 shabad class
  appear across more than one video in this shard, so held-out-video evaluation
  is currently class-starved. Treat this as proof that the data/eval plumbing
  works, then expand the imported samples before drawing model conclusions.
- After importing four shards, the held-out-video split had 1,507 usable
  silver-labeled clips across 17 videos. The split held out 4 videos, but most
  held-out line IDs were unseen in train. That is useful for long-term
  zero-shot/canonical retrieval work, but a class-ID centroid baseline can only
  score labels that were present in train.
- Added metadata-only shard diagnostics at `scripts/scan_hf_shards.py`. The
  scanner reads parquet metadata columns only, not `audio.bytes`, and writes
  `data/phase1/splits/hf_shard_scan_report.json` plus a Markdown summary.
- On the first four downloaded shards, the scanner saw 6,436 rows and 1,507
  eligible single-line examples. Only 8 canonical line classes and 10 shabad
  classes appeared in two or more videos, covering 88 examples by line and 202
  examples by shabad. This confirms that a seen-class held-out-video benchmark
  is useful but small; the next real benchmark must retrieve against the full
  canonical SGGS line index.

Immediate next steps:

1. Use the shard scanner before downloading or extracting more audio. Rank
   shards/videos by cross-video shabad and line overlap so imports are chosen for
   measurable evaluation value.
2. Keep reporting two evaluation tracks separately:
   - seen-line held-out-video accuracy, where the same canonical line appears in
     train audio and held-out video audio
   - unseen-line / zero-shot canonical retrieval, where the model must retrieve
     a canonical line that was not present as a training audio class
3. Replace the class-ID-only baseline with audio-to-full-corpus canonical
   retrieval:
   - audio span -> audio embedding
   - canonical Gurmukhi line/phrase -> deterministic Gurmukhi unit features
   - compare against the complete SGGS canonical line index
4. Add hard negatives for every positive span:
   - other lines in the same shabad
   - nearby lines in canonical order
   - commonly repeated/rahao lines
   - random SGGS lines
5. Use a frozen audio encoder as an acoustic feature source before training
   anything from scratch. Train only small Khoji-specific projection/retrieval
   heads first.
6. Build a focused human-reviewed validation set from held-out videos. Review
   50-100 caption-derived clips in the labeler so silver-label noise does not
   dominate model decisions.
7. Feed retrieval scores into the canonical graph decoder only after line/phrase
   retrieval has measurable signal.

### Next Executable Ticket: Full-Corpus Canonical Retrieval Harness

Goal:

```text
Evaluate audio spans against the complete canonical SGGS Gurmukhi line/phrase
index, not only against line IDs seen during training.
```

Scope:

- Build a canonical retrieval target table from the model-facing Gurmukhi corpus:
  - `line_id`
  - `shabad_id`
  - line order
  - normalized Gurmukhi units
  - phrase or word-window candidates
  - nearby line IDs
  - rahao/refrain metadata
- Build an evaluation manifest from labeled audio spans:
  - audio path
  - start/end time
  - source video ID
  - gold `shabad_id`
  - gold `line_id`
  - split membership
- Add an audio feature adapter:
  - start with the existing log-mel baseline for a cheap sanity check
  - allow a frozen pretrained audio encoder behind the same interface later
- Add a retrieval scorer:
  - audio span embedding -> candidate line/phrase scores
  - canonical Gurmukhi line/phrase features -> retrieval targets
  - top-k line and shabad outputs
- Add hard-negative candidate generation for each positive span:
  - same-shabad lines
  - previous/next canonical lines
  - rahao/refrain lines
  - similar first-letter or unit-overlap lines
  - random SGGS lines
- Add reports that always split results into:
  - seen-line held-out-video
  - unseen-line / zero-shot full-corpus retrieval

Acceptance:

- The harness can run on the current 1,507 imported silver-labeled examples.
- The candidate universe includes the complete canonical SGGS line index, not
  only training labels.
- Reports include line top-1/top-3, shabad top-1/top-5, false-confidence rate,
  and coverage/exclusion counts.
- Seen-line and unseen-line results are separate in both JSON and Markdown.
- The implementation uses only canonical Gurmukhi/unit features for text-side
  retrieval. It does not use transliteration, English translations, or generated
  text in the model-facing path.
- The graph decoder is not added until this harness shows measurable retrieval
  signal; otherwise tracker work would hide the retrieval failure.

Status as of 2026-06-03:

- Added the full-corpus retrieval harness at
  `scripts/evaluate_full_corpus_canonical_retrieval.py`.
- Added a reusable canonical target table and hard-negative generator:
  `src/khoji/canonical_retrieval_targets.py`.
- Added a reusable evaluation manifest builder:
  `src/khoji/canonical_retrieval_manifest.py`.
- Added a reusable log-mel audio feature adapter:
  `src/khoji/audio_features.py`.
- Added seen-line / unseen-line report helpers:
  `src/khoji/canonical_retrieval_reports.py`.
- Ran the harness on the current imported HF silver-label set:
  1,507 total examples, 1,130 train examples, 377 held-out-video test examples,
  and 60,555 canonical SGGS line targets.
- The held-out test set separated into 64 seen-line examples and 313 unseen-line
  / zero-shot examples.
- First cheap baseline result:
  - overall line top-1 `0.000`, top-3 `0.000`, top-5 `0.005`
  - seen-line line top-1 `0.000`, top-3 `0.000`, top-5 `0.031`
  - unseen-line line top-1/top-3/top-5 all `0.000`
  - shabad top-5 was `0.016` overall, `0.062` seen-line, and `0.006` unseen-line
- This is a useful negative baseline: the harness and reporting now expose that
  the cheap log-mel-to-unit projection is not enough. The next modeling step
  should replace the acoustic feature source or projection head before adding a
  graph decoder.

### Next Executable Ticket: YouTube Caption-Teacher Alignment

Goal:

```text
Use timed YouTube Punjabi auto-captions as noisy word/phrase timing suggestions,
then sanitize them against the canonical SGGS Gurmukhi graph before review.
```

This is the bridge from line-level labels to richer word/phrase supervision. It does
not make YouTube captions ground truth. It uses them as a teacher signal that can be
accepted, corrected, or rejected.

Motivation:

- The HF caption dataset gives useful line-level silver labels, but it usually does
  not provide reliable word, phrase, akhar, or phonetic-feature timings.
- YouTube `json3` auto-caption tracks can contain word-ish segments with token
  offsets. For the downloaded test video `zqp-GMgkxgI`, the Punjabi caption track
  had 6,075 non-newline caption segments and 4,860 segments with token offsets.
- Around `t=1138s`, the captions produced repeated Gurbani-like word groups such as
  `ਵਡਭਾਗੀ`, `ਹਰਿ ਪਾਇਆ`, and `ਜਨ ਨਾਨਕ ਨਾਮ ਵਿਗਾਸੇ`. These are not gold labels, but
  they are useful alignment proposals.
- A canonical sanitizer can remove or downweight words that do not fit the selected
  shabad and can map noisy caption words to canonical Gurmukhi words when confidence
  is high.

Input:

- A YouTube URL selected by the user.
- Or a repo-tracked URL queue file:

```text
data/youtube_caption_teacher_urls.txt
```

- Preferred in-domain source queue:

```text
data/sgpc_harmandir_sahib_urls.txt
```

- Canonical SGGS Gurmukhi unit corpus.
- Canonical line/phrase target table.

Implementation:

- Add a caption-teacher ingestion script:

```text
scripts/ingest_youtube_caption_teacher.py
```

- Add a SGPC/Harmandir Sahib source wrapper:

```text
scripts/ingest_sgpc_harmandir_sahib.py
```

- The script should be end-to-end from URL:
  - accept `--url`
  - accept `--url-file data/youtube_caption_teacher_urls.txt`
  - read one URL per non-comment line from the queue file
  - call `yt-dlp` to download a dataset-useful audio format
  - download Punjabi `pa-orig` and `pa` auto-caption tracks when available
  - prefer `json3` captions because they preserve token offsets
  - save all downloaded and derived artifacts inside the repo-local data tree
- Default output location:

```text
data/phase1/youtube_caption_teacher/<video_id>/
```

- Store raw and intermediate artifacts separately:
  - `audio.<ext>`
  - `captions.pa-orig.json3`
  - `captions.pa.json3`
  - `caption_tokens.jsonl`
  - `canonical_alignment_proposals.jsonl`
  - `summary.json`
  - `summary.md`
- Keep these artifacts ignored by default under `data/phase1/*` unless they are
  intentionally promoted for review or committed with explicit approval.
- Parse `json3` caption events into a timed token stream:
  - `token_text`
  - `start_ms`
  - estimated `end_ms`
  - caption language
  - source video ID
  - raw event/segment metadata
- Normalize caption Gurmukhi without using English transliteration:
  - strip speaker markers such as `>>`
  - remove caption artifacts such as `<unk>`
  - normalize punctuation and whitespace
  - preserve original token text for audit
- Retrieve candidate canonical shabad/line windows from caption token windows.
- Align noisy caption tokens to canonical shabad words:
  - allow insertions for ASR hallucinated words
  - allow deletions for missed canonical words
  - allow repeats for sung repetition
  - score by normalized Gurmukhi word match, akhar/unit overlap, and canonical order
- Emit separate pseudo-label artifacts, never gold labels:
  - source type: `youtube_auto_caption_teacher`
  - source video ID
  - candidate `shabad_id`
  - candidate `line_id`
  - optional `word_start_index` / `word_end_index`
  - token start/end times
  - confidence
  - alignment reason
  - raw caption words
  - canonical words
- Add a labeler review path where caption-teacher proposals can be accepted,
  corrected, or rejected.

Status as of 2026-07-02:

- Added a mobile-first caption review surface at `/mobile-review`.
- The page is designed for iPhone over Tailscale: native audio controls, large
  proposal navigation buttons, per-proposal play/loop controls, and one-tap
  accept/reject/uncertain decisions.
- The mobile page defaults to an `Unreviewed only` queue so long SGPC recordings
  can be reviewed in short daily sessions, while `All proposals` remains
  available for audits.
- Mobile review state is paged and compact: the phone gets a limited queue of
  reviewable proposals instead of the full long-recording proposal file, and
  audio uses `preload="none"` plus range requests to avoid fetching a full replay
  on page load.
- `Play Clip` uses a server-generated `/api/proposal-audio` MP3 excerpt around
  the active proposal, while the full `/api/recording-audio` player remains
  available for manual scrubbing. This keeps the iPhone review loop short and
  responsive even when the source recording is several hours long.
- Mobile review now prefers cached phrase-level caption proposals
  (`caption_phrase_proposals.v3.jsonl`) over the original one-token sanitizer
  proposals. The phrase layer groups a YouTube caption event, strips bracketed
  noise such as `[ਗੀਤ ਗਾਉਣਾ]`, searches the full canonical corpus, and applies
  nearby shabad context only as a soft score bonus before sending the item to the
  phone. This is necessary because a multi-hour SGPC broadcast can contain many
  shabads and occasional inserted lines from outside the locally dominant shabad.
- Mobile review decisions are written as append-only audit events in
  `<recording_id>.caption_reviews.jsonl` beside the recording manifest. This
  avoids corrupting sequential `.line_labels.tsv` files when reviewing proposals
  out of chronological order.
- Mobile review supports append-only undo: an accidental tap writes an `unreview`
  event, removes the proposal from the active latest-status map, and returns it
  to the unreviewed queue without deleting the original audit event.
- Corrected line choices can be recorded from the current shabad line list or
  full-corpus search results.
- The next step is a gold-label promotion/export tool that converts reviewed
  accepted/corrected proposal events into training labels with explicit rules.

### SGPC / Harmandir Sahib In-Domain Corpus

The first serious recurring corpus should be SGPC Sri Amritsar / Harmandir Sahib
livestream replays, not scattered YouTube kirtan. This deliberately narrows the
first production target:

```text
Harmandir Sahib livestream/replay audio -> canonical shabad/line tracking
```

Why this is the right wedge:

- consistent channel, room, microphones, and broadcast chain
- recurring daily source for new data
- long kirtan sessions with Punjabi auto-caption tracks
- future livestreams can become true held-out evaluation
- source-specific quality can be measured before generalizing to all kirtan

Source filtering:

- accept: SGPC `Gurbani Kirtan` titles with Punjabi `pa`/`pa-orig` captions
- reject for the kirtan model: `Katha`, `Hukamnama Katha`, `discourse`, and similar
  speech/discourse titles
- review manually: SGPC videos with ambiguous titles or missing caption metadata

Data discipline:

- keep the SGPC source manifest separate from generated labels
- keep YouTube captions as teacher/silver proposals, never as gold labels
- review selected proposals in the labeler before promoting them
- split by whole video/date, not random clips
- report SGPC in-domain performance separately from broader kirtan performance

Train/evaluate shape:

```text
older SGPC replay dates -> train
newer held-out replay dates -> dev
future livestream/replay date -> test
```

Katha/discourse videos should stay out of positive kirtan training for now. Later
they can become useful negative/out-of-domain examples for `non_kirtan`,
`no_gurbani_line`, or a separate katha quote-detection track.

Acceptance:

- Given only a YouTube URL, the script downloads the audio plus Punjabi auto-caption
  files and writes all raw/intermediate outputs under
  `data/phase1/youtube_caption_teacher/<video_id>/`.
- Given `--url-file data/youtube_caption_teacher_urls.txt`, the script processes each
  non-comment URL in the file and writes one output directory per video.
- The output is a reviewable JSONL artifact kept separate from human gold labels
  and HF silver labels.
- The segment around `t=1138s` produces timed caption-token proposals and canonical
  candidate matches for the repeated word groups observed there.
- Every emitted proposal includes provenance, confidence, and raw caption text.
- Low-confidence or non-canonical caption text is marked as unresolved instead of
  being forced into SGGS.
- The model-facing alignment path remains Gurmukhi/canonical-unit only. It does not
  use English translation, English transliteration, or generated text.
- These teacher labels are used to improve word/phrase supervision only after a
  small reviewed subset estimates precision.

## Phase 5: Constrained Decoder

Goal:

```text
Use model scores plus the graph to choose the most plausible current line/state.
```

Implementation:

- Start with dynamic programming or beam search.
- Inputs:
  - audio/text retrieval scores
  - deterministic Gurmukhi phrase/unit match scores
  - optional frame-level unit scores
  - previous tracker state
  - elapsed time since last confident move
- Outputs:
  - shabad_id
  - line_id
  - state
  - confidence
  - reason: same, next, repeat, rahao, wait, non_lexical

Acceptance:

- Can replay a labeled recording and produce stable line progression.
- Does not force false lines during non-lexical sections.
- Does not flicker between unrelated shabads.
- Can wait when a line has not resolved.
- Public output is always a canonical graph node, never generated text.
- Transition penalties can be tuned from labeled replay episodes before any RL-style
  policy learning is attempted.

## Phase 6: Frame-Level Gurmukhi Unit Model

Goal:

```text
Move beyond whole-span retrieval toward actual sung alignment.
```

Implementation:

- Train a CTC-style head over Gurmukhi units:
  - blank
  - non_lexical
  - word or akhar units
- Train from labeled line/phrase spans first.
- Add word/phrase labels as available.
- Decode only through the canonical graph.

Acceptance:

- Better line timing than span-level retrieval.
- Better handling of stretched sung words.
- Better repeat detection.
- Still no free-form text generation.

## Phase 7: Boundary And Wait Model

Goal:

```text
Teach Khoji when to wait, continue, repeat, or move to the next line.
```

Implementation:

Add auxiliary heads on top of audio features:

```text
line_start
line_continue
line_complete
phrase_repeat
non_lexical
wait
```

Training labels come from line spans and optional phrase labels.

Start supervised:

```text
audio features + graph state -> boundary/state labels
```

Then, if supervised transition rules are not enough, add offline policy optimization
over replayed episodes. The policy action space remains graph-constrained:

```text
wait
stay_on_line
advance_to_next_line
repeat_phrase
return_to_rahao
mark_non_lexical
mark_uncertain
```

Possible rewards:

- correct line/state over time
- low boundary timing error
- stable display without flicker
- wait instead of false advancement
- non_lexical instead of false line during alaap

Acceptance:

- The model can avoid disruptive fixed-window decisions.
- The tracker waits during unresolved phrases.
- Repeated fragments do not force false canonical advancement.
- Offline policy optimization improves tracker stability or boundary timing over the
  supervised rule baseline before it is kept.

## Phase 8: Distillation To Small Khoji Model

Goal:

```text
Reduce dependency on large pretrained encoders once the behavior is proven.
```

Implementation:

- Use the best frozen-encoder model as teacher.
- Train a smaller Gurbani-only audio encoder on:
  - labeled recordings
  - unlabeled Gurbani audio with reviewed high-confidence pseudo-labels
  - augmentation
- Preserve the same Unicode Gurmukhi unit vocabulary, deterministic indexes, and graph
  decoder.

Acceptance:

- Smaller model approaches teacher accuracy on held-out recordings.
- Latency improves enough for real-time use.
- Quality does not regress on sung kirtan.

## Evaluation

Reports should include:

```text
shabad top-1 / top-5
line top-1 / top-3
phrase/word-range overlap when labels exist
boundary timing error
false-confidence rate
non-lexical false-line rate
latency
human label minutes per useful span
active-learning yield vs random selection
pseudo-label precision on reviewed subsets
```

Separate every metric by:

```text
paath
sung kirtan
repeated phrase
non_lexical
noisy/accompanied
held-out recording
held-out shabad
```

Always split line/shabad retrieval reports into:

```text
seen label in train, held-out video
unseen label in train, held-out video / zero-shot canonical retrieval
```

The first track measures robustness to new performances of known lines. The
second track measures the actual Khoji goal: using audio evidence plus the
canonical Gurmukhi corpus to retrieve a line that was not previously seen as an
audio class.

## Near-Term Recommended Build Order

1. Build the Gurmukhi-only canonical corpus compiler.
2. Build the canonical shabad graph and deterministic Gurmukhi line/phrase index.
3. Upgrade the labeler to mark line/repeat/non-lexical/silence/uncertain spans.
4. Add optional word-range labels, driven by the canonical graph.
5. Build deterministic replay and graph-validation reports.
6. Add active-learning queues and one-click correction workflows.
7. Scan available HF parquet shards without audio extraction and plan imports
   around cross-video shabad/line overlap.
8. Build separate seen-line and unseen-line held-out-video reports.
9. Build the full-corpus canonical retrieval harness:
   - audio span -> embedding
   - complete SGGS Gurmukhi line/phrase index -> candidate universe
   - hard negatives -> retrieval metrics
   - seen-line and unseen-line held-out-video reports
10. Build the YouTube caption-teacher alignment track:
    - accept a user-selected YouTube URL or the repo URL queue file
      `data/youtube_caption_teacher_urls.txt`
    - download useful audio and Punjabi auto-captions with `yt-dlp`
    - save raw and derived artifacts under `data/phase1/youtube_caption_teacher/`
    - parse Punjabi `json3` auto-caption token timings
    - sanitize noisy caption words against canonical SGGS Gurmukhi words
    - emit reviewable word/phrase pseudo-labels with provenance and confidence
11. Train or tune the audio-to-Gurmukhi-line/phrase retrieval baseline only after
    the harness and caption-teacher reports are producing stable evidence.
12. Generate separated high-confidence pseudo-label artifacts from unlabeled audio.
13. Build the constrained decoder/tracker on top of graph and retrieval scores.
14. Tune tracker transition penalties from replayed labels.
15. Add offline policy optimization only if it beats the supervised tracker baseline.
16. Add frame-level CTC/unit modeling only after enough labels exist.

This order gives useful diagnostics early while still moving toward the real target
architecture.

## Key Decision Points

### Word Units vs Akhar Units

Start with word units for labels and retrieval. Add akhar units for CTC/alignment once
the line/phrase pipeline is working. The non-negotiable first step is Unicode
Gurmukhi conversion; akhar perfection can come later.

### Deterministic Index vs Learned Text Encoder

Start with deterministic Unicode Gurmukhi indexes over lines, phrases, words, and
units. Add a learned Gurmukhi text encoder only when deterministic indexing fails to
represent the needed similarity signal. This reduces model surface area while labels
are scarce.

### Contrastive Retrieval vs CTC

Use contrastive retrieval first because it is easier with few recordings. Add CTC when
precise timing and stretched singing become the bottleneck.

### Active Learning vs Full Manual Labeling

Do not label everything at full precision from the beginning. Label enough full
recordings to validate the graph and replay pipeline, then let the system select the
next most informative spans. Human time should go toward high-uncertainty boundaries,
repeats, non_lexical spans, and model disagreements.

### RL vs Supervised Tracker

Use supervised labels and graph transition penalties first. RL-like methods belong at
the tracker policy layer, not the audio encoder. Add offline policy learning only if
it improves measured stability, boundary timing, or false-advance rate over the
supervised decoder.

### Graph vs Pure Neural Tracker

Keep the graph. With a small dataset, the graph is the most reliable way to enforce
canonical SGGS structure and prevent hallucinated outputs.

### Pretrained Encoder vs From Scratch

Do not train the audio encoder fully from scratch at first. Freeze a strong pretrained
audio encoder, train small Khoji-specific heads, then distill later if needed.

## Definition Of Success

Khoji succeeds when it can:

- Listen to sung or recited Gurbani.
- Avoid inventing text.
- Use only canonical Gurmukhi text in the recognition path.
- Identify the current shabad and line.
- Wait when there is not enough evidence.
- Handle repeated phrases and rahao returns.
- Mark non-lexical/alaap instead of forcing a false line.
- Improve with a small number of precisely labeled recordings.
