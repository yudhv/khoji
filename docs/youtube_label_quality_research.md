# YouTube Gurbani Label Quality Research

Research date: 2026-10-09. Scope: fast, high-quality bulk YouTube labeling for
SGPC/Harmandir Sahib kirtan, not an iOS collector. This is a research memo, not
an implementation or authorization to download media, call paid APIs, or promote
labels. No model, OCR, or alignment experiment was run for this memo.

## Fresh Source Inventory And Capability Boundary

**Parent-supplied audit findings, received during this research on 2026-10-09;
not independently recomputed here:** the six cached July 6-12 SGPC sources are
titled `LIVE (Audio)`, expose only `pa-orig` automatic captions, and have no manual
subtitle tracks; `live_chat` is not a human transcript. The cached manifest covers
51.34 hours. The supplied category totals are 25.42 hours never audio judged,
5.81 hours `goldish_canonical`, 5.61 hours `goldish_raw`, 12.48 hours review, and
2.03 hours no-voice. These rounded categories total 51.35 hours; preserve the
manifest total and reconcile exact durations before publishing aggregate claims.
Source: direct parent/user audit update in this task, not an external benchmark.

**Implication/proposal:** none of these category names alone establishes human
verification. Preserve original status/provenance and audit history; do not
rename `goldish_*` to gold or count unjudged hours as acoustically checked.
`LIVE (Audio)` makes useful broadcast overlays uncertain, not proven absent.
The parent is capturing a frame sample; defer OCR investment until that sample
shows actual Gurbani text. One useful frame establishes feasibility at that
instant, not coverage or synchronization across six recordings.

The same parent-supplied probe returned an explicit unsupported notice for native
`local_audio` attachments. **Current Codex agents cannot directly listen through
that attachment path.** Text/image audits and conservative report packets remain
useful, but cannot verify what was sung, silence, or acoustic boundaries. The
audio gates below require a human listener or a separately executed audio system
with independently audited performance; another text-only agent is not another
acoustic judge. Offline ASR remains a proposed tool workflow, not an already
available listening capability. No further OpenAI capability research was done.

## Recommendation

**Use automatic captions for discovery, independently extracted broadcast text
for candidate identity where it actually exists, and blind audio evidence for
verification. Align only after deciding what was actually sung.** Start with a small audited batch, then
scale the subset that passes a measured precision gate. Keep everything else as
weak proposals. This is a proposed workflow, motivated by documented caption and
ASR errors, alignment's dependence on supplied text, and dependent weak-label
sources; it is not a validated SGPC recipe. [YouTube][yt], [Whisper][whisper],
[NVIDIA NFA][nfa], [weak-supervision research][dependencies].

YouTube explicitly describes automatic captions as machine-generated, warns of
misrecognition, and recommends reviewing them. Punjabi is supported for uploaded
videos; the same page currently limits live automatic captions to English.
**Plan around replay caption availability, not an assumed live Punjabi feed.**
Neither Punjabi auto-captions nor their timestamps are human ground truth.
[YouTube Help][yt]

## What The Current Checkout Establishes

These are source-code/document observations, not fresh accuracy measurements:

| Observation | Consequence | Local evidence |
| --- | --- | --- |
| Caption files are parsed and matched against canonical words; `pa-orig` and `pa` are both requested, with exact-token deduplication. | Track variants are not two independent teachers. Slightly different duplicates still need provenance-aware handling. | [Caption teacher](../src/khoji/youtube_caption_teacher.py), `DEFAULT_CAPTION_LANGUAGES`, `dedupe_caption_tokens` |
| Multiword caption segments receive evenly divided word intervals in `parse_json3_caption_tokens`. | Some word timestamps are interpolation, not measured acoustic boundaries. Preserve this distinction downstream. | [Caption parser](../src/khoji/youtube_caption_teacher.py), `token_duration` and `token_start` calculation |
| `proposal_is_training_safe` checks membership in `exact`, `orthographic_variant`, or `sequence_safe`. | This means text-matching eligibility, not verified audio correctness or calibrated probability. Do not report its count as verified training hours. | [Status gate](../src/khoji/youtube_caption_teacher.py), `SAFE_PROPOSAL_STATUSES`, `proposal_is_training_safe` |
| The audio-teacher prompt already forbids captions, candidate IDs, remembered-line completion, and invented repetition. | Reuse this evidence-isolation contract for local teachers; a prompt alone does not demonstrate compliance. The existing paid API script was only read, not run. | [Audio-teacher prompt](../scripts/label_audio_windows_with_gemini.py), `PROMPT` |
| The SGPC plan separates silver/gold labels and splits by complete video/date. | Retain these boundaries when switching from manual collection to bulk labeling. | [SGPC plan](gurbani_constrained_alignment_plan.md#sgpc--harmandir-sahib-in-domain-corpus) |

## Critical Failure Modes

### 1. Forced Alignment Is Not Transcript Verification

Forced alignment assigns a supplied token sequence to acoustic emissions. It
does not first establish that this is the correct sequence. NVIDIA likewise
states that more accurate reference text improves alignment. Therefore a returned
timestamp, even with a favorable path score, cannot certify an automatically
selected canonical line. This is an inference from the documented interfaces,
not a claim that alignment scores contain no useful acoustic evidence.
[TorchAudio tutorial][ctc], [NVIDIA NFA][nfa]

CTC segmentation can help reject bad transcript/audio matches using alignment
scores, but its maintainers say thresholds depend on dataset/model/text
conversion, and warn that partial repetitions can disrupt alignment. Kirtan
repetition must be represented in the *performed* sequence; do not align a
canonical shabad printed once against a performance that repeats or reorders it.
The latter is a proposed adaptation, not a tested result. [CTC segmentation][seg]

**Proposed test:** compare the selected line against same-shabad near-neighbors,
an unrelated line, and no-intelligible-text windows. Reject weak margins and
incomplete token coverage. Establish thresholds against listener judgments;
"alignment succeeded" must never be the acceptance condition. Inspect onset/end
errors separately from line identity. [NFA evaluation guidance][nfa],
[CTC score guidance][seg]

### 2. Canonical And Semantic Hallucination

Whisper's model card documents text absent from audio and repetitive generation.
It also warns that performance varies across languages and requires domain
evaluation. No inspected source establishes accurate sung-Gurbani recognition.
[Whisper model card][whisper]

**Pipeline inference:** canonical lookup can convert a garbled caption into a
valid but wrong verse. An ASR/LLM that knows Gurbani can complete a familiar line
after hearing only a fragment; an embedding can retrieve related content without
verifying exact words. Legal canonical IDs eliminate invented IDs, not wrong
selections. The local assessment explicitly distinguishes semantic similarity
from exact sung wording. [Khoji assessment](embeddinggemma2_kirtan_assessment.md),
[Whisper limitations][whisper]

**Proposal:** retain raw heard text, raw OCR, candidate lists, and the canonical
selection as different fields. Never replace raw evidence with corrected text.
Label a partial phrase as partial, with its observed word range; do not claim a
full-line transcript or infer unheard endings. Preserve all text-equivalent
canonical IDs when the audible fragment cannot distinguish them. This follows
the existing ambiguity policy, rather than assuming every clip identifies one
unique canonical location. [Khoji assessment](embeddinggemma2_kirtan_assessment.md)

### 3. OCR Is Separate Evidence, Not An Independent Oracle

Tesseract publishes a Punjabi `pan` model and documents image preprocessing,
single-line/block segmentation, and dictionary controls. These establish an
offline OCR option, **not** accuracy on SGPC fonts, overlays, compression, or
Gurbani orthography. [Tesseract models][tess], [Tesseract quality guide][tessquality]

**SGPC-specific hypotheses to audit:** displayed text may lead or lag the singer,
remain visible through instrumental passages, show several lines simultaneously,
or include translations and unrelated tickers. No broadcast frames were inspected
in this pass; overlay availability, selection practices, and lag are unverified.
An OCR result directly supports "these glyphs were displayed," not "these words
were sung throughout this interval." These are failure scenarios, not observed
rates or documented SGPC behavior.

**Proposed isolation:** OCR receives only the cropped broadcast pixels; ASR
receives only audio, without titles, caption text, candidate verses, or IDs.
Store both outputs before corpus lookup. A multimodal model given both inputs
cannot supply two independent votes. Multiple prompts to one model, the two
caption-track variants, OCR across unchanged frames, and ASR plus alignment from
the same acoustic model all share evidence. Weak-supervision research explicitly
models dependencies and shows that misspecified dependencies can hurt outcomes;
do not multiply confidence values as though these sources were independent.
[Data programming][dp], [dependency misspecification][dependencies]

**Proposal:** measure joint-error rates for each agreement pattern on blind human
audits. Raw OCR/ASR agreement before canonical correction is stronger evidence
than both being snapped to the same corpus entry, but still not proof. Stratify
by broadcast date/layout and distinguish correct displayed text from correct
sung text. This is a conservative application of the dependency findings, not a
claimed numerical benefit. [Dependency misspecification][dependencies]

## Offline Tools Worth A Bounded Pilot

| Tool | Documented capability | Fit and unresolved work |
| --- | --- | --- |
| Tesseract `pan` | Published Punjabi OCR weights; configurable crop segmentation and dictionaries. [Models][tess], [guide][tessquality] | First cheap broadcast-text baseline. Try tightly cropped Gurmukhi, line/block segmentation, and dictionary-disabled output. Audit character distinctions and preserve originals. No SGPC benchmark established. |
| AI4Bharat Punjabi IndicConformer | Punjabi hybrid CTC/RNNT model, with local inference examples and CTC decoding. The card is MIT-tagged but weight access requires accepting its conditions. [Model card][indic] | Candidate blind audio teacher and source of native-token CTC emissions. Verify tokenizer coverage, checkpoint loading, and frame timing on short local clips first. CTC and RNNT decoders share an encoder, so are not independent teachers. |
| NeMo Forced Aligner | Supports CTC and hybrid CTC-Transducer models in CTC mode; produces token/word/segment alignment files. [NFA][nfa] | Candidate timing stage for an accepted performed transcript. Compatibility with the AI4Bharat NeMo fork/checkpoint was not tested. `align_using_pred_text=true` aligns the model's own transcript, not a second verification. |
| `ctc-segmentation` | Consumes CTC activations, locates transcript segments, and supplies filter scores. [Repository][seg], [original paper][segpaper] | Candidate for long-recording coarse segmentation after sequence identification. Adapt actual token IDs and emission stride; do not assume character-only Gurmukhi or monotonically sung canonical order. |
| Whisper via `faster-whisper` | Local transcription, batching, and quantized inference are documented. [Repository][faster] | Optional second acoustic family, not gold. Benchmark on the available hardware and SGPC audit set; published hardware timings are not a throughput promise here. |
| WhisperX | Requires a suitable alignment model; inspected default mappings contain no `pa` entry and the loader expects a compatible wav2vec2 CTC model. [Source][whisperx] | Not a demonstrated plug-and-play Punjabi aligner. Its documented loader is not a drop-in adapter for an arbitrary NeMo checkpoint. |
| MMS-FA / `ctc-forced-aligner` | MMS uses normalized romanized tokens; the wrapper also supports native-vocabulary models. [MMS tutorial][mms], [wrapper][ctcwrapper] | Default romanization conflicts with Khoji's Gurmukhi-only recognition constraint. Do not silently adopt it. Native Gurmukhi-compatible emissions are the preferred path; any exception requires a separate explicit decision. |

Dependency warning: the TorchAudio forced-alignment tutorial marks the relevant
APIs deprecated in 2.8 and removed in 2.9. Use it for the algorithm explanation,
not an assumption that old snippets run on current installations. Pin and smoke
test a chosen stack before scheduling bulk work. [TorchAudio][ctc]

The IndicConformer card itself has inconsistent sample-rate wording and example
checkpoint spelling; its conversion command specifies 16,000 Hz mono. Treat the
repository/tokenizer and a successful local smoke test as the integration check,
not a copied code snippet. No models were downloaded here. [Model card][indic]

## Proposed Fast Bulk Workflow

All steps below are proposals. Optimize **verified usable audio per reviewer
minute**, not raw downloaded hours or the number of canonical matches.

1. **Pilot existing assets first.** Select several complete SGPC replay dates,
   including transition-heavy and low-confidence portions, with separate
   calibration and held-out dates. Freeze source IDs, hashes, and label versions.
   Extend the existing video/date split discipline; do not relabel its test set
   into training. [Existing SGPC plan](gurbani_constrained_alignment_plan.md#sgpc--harmandir-sahib-in-domain-corpus)
2. **Collect cheap evidence once.** Reuse raw captions. For accessible video,
   first inspect the parent's frame sample for a real text overlay; skip the OCR
   branch if the sources are audio-only/static images without usable text.
   Where overlays exist, start sampling around one frame/second, detect changes, and refine
   near transitions; this sampling rate is a pilot choice, not verified adequate.
   Cache raw cropped-frame hashes, timestamps, OCR strings, and change intervals.
   Use display intervals only as broad search regions. Tesseract supports the
   proposed crop/segmentation controls, but the temporal workflow needs testing.
   [Tesseract guide][tessquality]
3. **Transcribe blind, then retrieve.** Once a separate local audio tool is
   available and smoke-tested, batch overlapping short audio windows
   through one local teacher. Preserve repetitions and uncertainty, reconcile
   overlap without deleting real repeated singing, then retrieve shabad and line
   candidates. Spend a second teacher on disagreements plus a random sample of
   agreements. Retain a Gurmukhi-only content path and the existing prompt's
   blindness rules. [Current teacher contract](../scripts/label_audio_windows_with_gemini.py),
   [local batching option][faster]
4. **Separate identity from timing.** First choose an observed phrase/line and
   its performed repetition sequence. Then align its native-token text locally,
   allowing unknown/non-lexical gaps. Reuse cached emissions instead of rerunning
   the encoder for each candidate. Check that the selected tokenizer can express
   every retained Gurmukhi distinction. This design follows the separation of
   emissions, tokens, and alignment in the documented APIs. [CTC tutorial][ctc]
5. **Export conservative intervals.** Prefer a correctly labeled interior phrase
   to a full caption interval that includes silence, another line, or an unknown
   transition. Record line identity, observed word range, timing uncertainty,
   and non-vocal/unknown states independently. These are proposed extensions of
   the current explicit span types and review fields. [Line-label format](line_labeling.md)
6. **Promote by evidence tier.** Keep `weak_caption`, `cross_modal_silver`, and
   `human_verified` separate. Cross-modal agreement plus calibrated acoustic
   checks can qualify for silver, never retroactively human gold. Queue conflicts
   and uncertain boundaries for review; randomly audit accepted agreements too.
   This applies the source-dependence warning and existing silver/gold policy.
   [Data programming][dp], [SGPC plan](gurbani_constrained_alignment_plan.md#sgpc--harmandir-sahib-in-domain-corpus)

Suggested provenance fields: video/date and source offset; caption track/event;
raw OCR crop/hash and display interval; raw ASR and teacher revision; canonical
corpus revision, candidate IDs, and equivalence set; observed word range;
alignment model/tokenizer/revision and scores; boundary uncertainty; acceptance
rule version; review result; split. This is a proposed schema, not an existing
implementation. Keep provenance outside recognition content, consistent with
the [current input policy](embeddinggemma2_finetuning_and_collection_plan.md).

## Acceptance Gates Before Scaling

The following numerical targets are **proposed**, not measured results or
literature guarantees. Calibrate rules on one set, then audit a separate set.

| Claim | Independent check | Proposed gate |
| --- | --- | --- |
| Accepted labels identify audible content | Gurmukhi-competent listener judges audio before seeing proposed labels; resolve disagreements with a second listener. Score exact ID and text-equivalent identity separately. | At least 98% accepted-label precision, with confidence intervals and date-stratified counts; report acceptance coverage alongside precision. |
| Timings describe singing, not caption display | Manually mark representative onsets/ends, repetitions, and transitions; compare predicted bounds. NFA recommends reference-boundary comparisons. [NFA][nfa] | At least 95% of audited line boundaries within 0.5 seconds, or export only separately audited safe interiors. Phrase labels do not establish word-timing quality. |
| Unknown audio is rejected | Blind audit of silence, accompaniment, alaap, unrelated speech, and unsupported text. | At most 1% false acceptance on this negative slice; report its size and uncertainty separately. |
| Bulk work is actually useful | Measure elapsed processing, reviewer minutes, accepted unique audio hours, and unresolved rate. | Scale only after measuring these quantities; no throughput prediction from other hardware. |
| Labels improve recognition | Compare reviewed-only training against the same setup plus silver on untouched recording/date holdouts. | No regression in accepted-line precision or negative rejection; report coverage and uncertainty, not training loss alone. |

A small spot check is triage, not proof of 98% precision. As an explicit
calculation, 150 independent random accepted examples with zero errors give a
one-sided 95% exact-binomial lower bound of `0.05^(1/150) = 0.9802`. Repeated
phrases/windows from the same broadcast are not 150 independent examples; report
per-date results and use a cluster-aware interval or expand the audit. A
disagreement-enriched review queue is useful for repairs but cannot estimate
overall accepted-label precision without accounting for its sampling design.

### Cheap Falsification Pass

- Compare same-shabad near-neighbor and unrelated transcripts against the same
  audio. A system that confidently timestamps every option fails verification.
- Shift the visual-caption interval forward/backward, and mask the candidate
  wording from the audio teacher. Detect dependence on displayed text or prior
  suggestions instead of the waveform.
- Include clips ending mid-line, repeated half-lines, instrumental intervals
  under an unchanged overlay, and simultaneous multi-line overlays.
- Audit raw evidence agreement separately from agreement after canonical
  correction. Deduplicate track variants and repeated uploads of one broadcast
  before splitting.
- Check exact Gurmukhi distinctions and equivalent canonical occurrences; never
  count an inaudibly distinguishable ID as a verified unique location.

Immediate next step under the supplied capability limit: finish the parent's
conservative evidence packets and frame feasibility check, clearly marking
unheard audio as unverified. Text-only review can flag contradictions and rank
work for listeners; it cannot upgrade acoustic truth. If OCR is unavailable,
use captions plus a blind local audio teacher and human calibration, accepting
that two acoustic systems can still make correlated errors.

These are proposed adversarial checks derived from the failure modes above, not
experiments performed in this pass. None of the inspected external sources or
local files establishes the accuracy, coverage, overlay latency, or processing
speed of this combined SGPC workflow. The next useful deliverable is an audited
pilot report, not a large automatically "verified" corpus.

## Primary Sources

Links were inspected on 2026-10-09; moving documentation and model access can
change. No secondary-source performance claims are used.

[yt]: https://support.google.com/youtube/answer/6373554?hl=en
[whisper]: https://github.com/openai/whisper/blob/main/model-card.md
[ctc]: https://docs.pytorch.org/audio/master/tutorials/ctc_forced_alignment_api_tutorial.html
[nfa]: https://docs.nvidia.com/nemo-framework/user-guide/latest/nemotoolkit/tools/nemo_forced_aligner.html
[seg]: https://github.com/lumaku/ctc-segmentation
[segpaper]: https://arxiv.org/abs/2007.09127
[dp]: https://pmc.ncbi.nlm.nih.gov/articles/PMC5985238/
[dependencies]: https://arxiv.org/abs/2106.10302
[tess]: https://github.com/tesseract-ocr/tessdata_best
[tessquality]: https://tesseract-ocr.github.io/tessdoc/ImproveQuality.html
[indic]: https://huggingface.co/ai4bharat/indicconformer_stt_pa_hybrid_ctc_rnnt_large
[faster]: https://github.com/SYSTRAN/faster-whisper
[whisperx]: https://github.com/m-bain/whisperX/blob/main/whisperx/alignment.py
[mms]: https://docs.pytorch.org/audio/stable/tutorials/forced_alignment_for_multilingual_data_tutorial.html
[ctcwrapper]: https://github.com/MahmoudAshraf97/ctc-forced-aligner
