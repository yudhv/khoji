# EmbeddingGemma 2: Kirtan Retrieval Assessment

Original research: 2026-10-06. Updated status: 2026-10-08.
Scope: Punjabi/Gurmukhi audio evidence, exact-text retrieval, and adaptation.
The original assessment below preceded model execution. A frozen inference
experiment has since completed; no fine-tuning has run. See the measured results,
limitations, and next steps in the
[fine-tuning and collection plan](embeddinggemma2_finetuning_and_collection_plan.md).

## Decision

**Plausible candidate for a bounded audio-to-canonical-text experiment, not a
validated kirtan recognizer.** Google documents audio/text similarity and
multimodal fine-tuning, but the inspected sources do not establish reliable
EmbeddingGemma 2 retrieval of sung Gurbani lines in Gurmukhi. [1], [2], [3]

The existing [alignment plan](gurbani_constrained_alignment_plan.md) already
prioritizes contrastive retrieval, then CTC. EmbeddingGemma 2 is a candidate for
the next encoder experiment within that architecture. Inspection of
[`evaluate_full_corpus_canonical_retrieval.py`](../scripts/evaluate_full_corpus_canonical_retrieval.py)
confirmed that its baseline uses normalized unit-count text vectors and
ridge-mapped log-mel features. These are **not** existing
EmbeddingGemma-compatible corpus vectors; the canonical text must be embedded
again using the chosen checkpoint.

Google lists 740M parameters for the complete model and 570M for text plus
audio with vision disabled. It produces 768-dimensional embeddings. Audio uses
25 tokens per second of an 8,192-token context, permitting roughly 327 seconds
when no other content uses that budget. This is input capacity, not a streaming
latency or temporal-alignment guarantee. [1][9]

## Primary Evidence

| Question | Observed evidence | What it does not establish |
| --- | --- | --- |
| Punjabi/Gurmukhi capability? | The model card claims broad multilingual coverage, warns that performance varies by language, and reports aggregate audio scores: MSEB Retrieval MRR@10 **69.54**, MAEB mixed-metric mean **49.39**. [1] | No model-specific Punjabi/Gurmukhi, Gurbani, or kirtan result was located. These numbers are not exact-line accuracy percentages. |
| Direct audio-to-text matching? | Google's demo ranks an English spoken sentence above a generic speech description and white-noise description. [2] | Three unlike candidates do not test near-identical verses, singing, or corpus-scale retrieval. |
| Relevant speech benchmarks? | MSEB's retrieval evaluation uses spoken questions and Wikipedia page/passage/span targets; its published retrieval language set does not include Punjabi. [4] | Answer retrieval is not identification of the exact words sung. |
| Sung lyrics or Punjabi anywhere in the benchmark evidence? | The MAEB paper/task collection includes JamAlt lyric audio/text retrieval in German, English, Spanish, and French; FLEURS tables include Punjabi (`pa`) and SIB-FLEURS includes `pan_Guru`. [5] | Those tables evaluate other models, not EmbeddingGemma 2. No per-task JamAlt/Punjabi result or exact task manifest behind Google's aggregate was located. Do not claim either that lyrics/Punjabi benchmarks are absent or that this model passed them. |
| Can weights be adapted? | Google's tutorial uses `SentenceTransformerTrainer` with `MultipleNegativesRankingLoss`; it explicitly permits audio-waveform columns and instructs loading the audio encoder for audio training. The worked result uses only three text/image triplets. Sentence Transformers also documents multimodal training. [3][6] | This supports an implementation path, not demonstrated audio fine-tuning, Punjabi transfer, required label volume, or held-out kirtan improvement. |

Evidence boundary: inspected Google's card, inference/training docs and release
guide, MSEB, MAEB, and Sentence Transformers documentation; searched the model
name with Punjabi, Gurmukhi, lyrics, and JamAlt. No target-task evidence found is
**not** proof that none exists. Google's pages sometimes failed through web
open; their search-index text was readable, and the card was also reachable by
direct HTTP. No checkpoint or benchmark artifacts were executed during that
original research pass; see the dated update above for subsequent work. [1]-[9]

## Adaptation Limits and Invariants

- **Shared space is mandatory.** Unrelated encoders' vectors are not compatible
  merely because their dimensions match; they need joint alignment training
  (one side can remain frozen). Use text and audio from the same EmbeddingGemma 2
  checkpoint. Rebuild corpus embeddings whenever the shared backbone, text path,
  projection, pooling, or text preprocessing changes. Keep checkpoint/index
  versions coupled. Do not compare its audio vectors directly with the local
  unit-count baseline, another text embedder, or an independently adapted text
  checkpoint. This operational requirement follows from the framework's explicit
  warning about unaligned encoder spaces. [7]
- **Exact wording is a separate target.** Semantic proximity can reward the
  wrong Gurbani verse when candidates share vocabulary or meaning. Test
  one-word differences, repeated refrains, partial phrases, and neighboring
  lines. MAEB's acoustic-versus-linguistic performance differences reinforce the
  need for task-specific checks, not a prediction of this model's failure. [5][10]
  Identical canonical spans at multiple locations are valid multiple positives;
  audio of that span alone cannot identify a unique occurrence.
- **Negatives need canonical identity checks.** Ranking loss uses other batch
  positives as negatives; Sentence Transformers warns about false negatives.
  Repeated recordings of the same line and identical spans must not repel one
  another. Group/mask equivalent positives; string deduplication alone will not
  catch different IDs or overlapping crops. Mine genuinely different, reviewed
  near-neighbor verses, not merely high-similarity candidates. [8]
- **Noisy labels are weak supervision.** Per the task brief, labels come from
  YouTube captions with some human review. Wrong lines, shifted boundaries, and
  crops containing several lines supply contradictory supervision. As an
  engineering hypothesis, contrastive training can also learn performer,
  accompaniment, or recording identity instead of words. More weak pairs do not
  guarantee repair of missing phonetic distinctions. Keep reviewed and weak
  labels separate; compare reviewed-only training with a controlled weak-label
  addition. Preserve uncertainty instead of forcing every crop to one line.
- **Pooling is not alignment.** The documented output is mean-pooled. A pooled
  vector and similarity score cannot deliver word timings. Sliding windows may
  identify approximate intervals; word-level progress still needs a separately
  evaluated temporal model/CTC or alignment stage. [1] Line-labeled crops alone
  do not provide a word-timing oracle.
- **No-English content policy must include prefixes.** Disable automatic English
  task prefixes and explicitly test prompt-free Gurmukhi encoding under the
  strict requirement; omission is supported but may lower precision. [1] Check
  the actual processed text, not only a missing `prompt_name` argument. Never add
  translations, transliterations, captions, titles, or label IDs as recognition
  content. A prefixed comparison would need an explicit policy exception.
- **Similarity is not a calibrated probability.** Do not label a cosine score as
  confidence percent; fit acceptance rules on disjoint development recordings
  and measure precision/coverage on test recordings. [10] Do not infer mobile
  audio latency from image benchmarks or a consumer-device positioning claim:
  Google's edge post reports image timings, which do not measure this audio
  workload. [9][11]

## Proposed Evaluation, Not Established Findings

1. **Freeze a small, independently reviewed test first.** Reuse available
   reviewed vocal/unknown spans first and report the sample and recording
   counts. A small pilot can screen the model; it cannot establish broad
   production accuracy. Expand review only where the pilot exposes gaps. Hold out whole
   recordings and whole video days, keeping reuploads and overlapping crops in
   the same split. Keep test audio out of training, mining, and threshold tuning.
   Report singer/day diversity; add unseen-shabad analysis where feasible.
   Canonical text remains available to the retrieval index, including held-out
   shabads. Review gold audio directly, not only the caption teacher's proposal.
2. **Make the oracle unambiguous.** Store source/day, crop boundaries, review
   status, accepted canonical line/span IDs, and unknown/multi-line flags.
   Separate exact-text equivalence from unique corpus occurrence. Include
   partial/repeated lines, near-identical verses, instruments/alaap, speech,
   transitions, and clips where the identifying word has not yet been sung.
   Validate canonical Unicode Gurmukhi and normalization without collapsing
   meaningful orthographic differences. Recognition content is audio plus
   canonical Gurmukhi only; all other fields are evaluation metadata.
3. **Establish frozen baselines before adaptation.** Compare the existing
   SURT-to-text retrieval path and simple log-mel retrieval baseline with
   prompt-free, frozen EmbeddingGemma 2 audio/text retrieval on
   identical splits. Evaluate whole-corpus shabad shortlisting, oracle-known
   shabad line retrieval, and end-to-end predicted-shabad line retrieval
   separately. Include text-only near-verse retrieval as a diagnostic of whether
   the text side distinguishes canonical alternatives. Do not mix embedding
   spaces between baselines.
4. **Adapt only after the baseline.** Start with reviewed
   `(audio crop, canonical Gurmukhi span)` positives and verified hard negatives,
   using the documented multimodal trainer. Keep audio enabled; the image
   tutorial's `audio_config=None` must not be copied. Use bfloat16/float32, not
   float16. [3] Audit which parameters receive gradients; projection-only or
   partial-freeze experiments are proposals, not documented Punjabi recipes.
   Re-embed the corpus for each adapted shared/text checkpoint. Compare
   reviewed-only versus reviewed-plus-weak labels with the same held-out test.
5. **Report retrieval, rejection, and runtime separately.** Measure shabad
   Recall@1/5/10, exact-line/span top-1 and MRR, hard-negative errors, accepted
   precision versus coverage, and false acceptance on unknown audio. Break out
   text-equivalent but wrong-occurrence predictions. Bootstrap uncertainty by
   recording/day, not overlapping windows. Pre-register acceptance thresholds
   on development data; preserve raw ranked candidates for independent review.
   Measure audio preprocessing, embedding, search, memory, and p50/p95 latency
   on the actual target device and clip durations, separately from clip waiting
   time. Word-timing quality is a separate later evaluation.
6. **Promotion gate and falsification.** Promote only with a reproducible gain
   over frozen/local baselines at a pre-agreed precision/coverage target, no
   material hard-negative regression, and acceptable measured runtime. Inspect
   high-confidence wrong matches; verify file-name/caption/title leakage is
   absent; test the same line across performers and different lines within one
   recording. Gains only on random-window splits or caption-derived test labels
   do not establish generalization. Without reviewed gold, report exploration,
   not verified recognition capability. Preserve the contrastive-first/CTC plan.

## Sources

All accessed 2026-10-06; primary sources only. URLs are mutable unless versioned.

[1]: https://ai.google.dev/gemma/docs/embeddinggemma/model_card_2
[2]: https://ai.google.dev/gemma/docs/embeddinggemma/multimodal-embeddinggemma-with-sentence-transformers
[3]: https://ai.google.dev/gemma/docs/embeddinggemma/fine-tuning-multimodal-embeddinggemma-with-sentence-transformers
[4]: https://proceedings.neurips.cc/paper_files/paper/2025/file/2c878aec1c052a835511c262033ad348-Paper-Datasets_and_Benchmarks_Track.pdf
[5]: https://arxiv.org/html/2602.16008v1
[6]: https://sbert.net/examples/sentence_transformer/training/multimodal/
[7]: https://sbert.net/docs/sentence_transformer/training_overview.html
[8]: https://sbert.net/docs/package_reference/sentence_transformer/losses.html
[9]: https://developers.googleblog.com/en/embeddinggemma-2-the-developer-guide/
[10]: https://sbert.net/examples/sentence_transformer/applications/semantic-search/
[11]: https://developers.googleblog.com/en/google-ai-edge-with-embeddinggemma-2/

- [1] Google model card: benchmarks, task prefixes, pooling, limitations.
- [2] Google multimodal inference guide: English audio/text demonstration.
- [3] Google multimodal training guide: trainer, audio inputs, example limits.
- [4] MSEB paper, Appendix B: retrieval task and language definitions.
- [5] MAEB v1 paper: Tables 14, 29, 33, 35-36; Sections 4.1 and Appendix D.
- [6] Sentence Transformers multimodal training documentation.
- [7] Sentence Transformers training overview: unaligned Router warning.
- [8] Sentence Transformers ranking losses: negatives and duplicate handling.
- [9] Google developer guide, published 2026-10-06.
- [10] Sentence Transformers semantic search: similarity-ranking semantics.
- [11] Google AI Edge release post: image-latency evidence boundary.
