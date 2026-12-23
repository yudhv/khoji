# Agile Deliberation: Inspiration for Khoji's Audio Classifier

Recorded: 2026-11-05. Status: inspiration memo. It is not a plan or an
authorization to run paid model calls or promote labels. Nothing from the
upstream repo was installed or run against Khoji audio.

## Sources

- Code: [google-research/agile_deliberation][code] (Apache 2.0, research
  prototype, "not an officially supported Google product").
- Paper: Wang, Stretcu, et al., *Agile Deliberation: Concept Deliberation for
  Subjective Visual Classification*, CVPR 2026. [arXiv 2512.10821][arxiv],
  [CVF open access][cvf].
- Blog: [Agile Deliberation: How AI helps humans define the gray areas][blog],
  Google Research, 2026-11-04.

## What It Is

The paper builds image classifiers for subjective concepts such as "healthy
food" or "pay-to-play" clickbait. The authors argue that, for these concepts,
**the person's definition is not fixed before labeling. It forms as they see
borderline examples.** Standard labeling assumes a stable definition, so it
breaks down here. [blog]

There are two stages. [arxiv]

1. **Concept scoping.** The concept is split into at most three *unit concepts*
   joined by AND/OR. An LLM expands each unit into candidate positive and
   negative subconcepts, such as "fresh fruit" (positive) and "fried fast food"
   (negative). Each subconcept is shown with retrieved examples, and the user
   keeps, flips, or drops it. The result is a structured definition that serves
   both as the human labeling guide and as the classifier prompt.
2. **Concept iteration.**
   - An LLM proposes diverse *borderline queries*, and each one retrieves 50–100
     items.
   - Near-duplicates are removed. The rest are embedded and grouped into
     possibly overlapping clusters with dictionary learning.
   - Clusters are treated as bandit arms and picked with UCB. Clusters that keep
     yielding informative feedback are favoured. "Solved" clusters, where the
     user and the model agree, are downweighted.
   - Inside a cluster, a VLM writes a one-sentence summary per item. The system
     picks at least five items whose summaries sit close together, so each batch
     shows **one ambiguity dimension**.
   - The user labels each item in or out of scope and can add a short reason. An
     LLM turns the reasons into M candidate definitions and keeps the one with
     the best F1 on all labels so far. The user can then edit it by hand.

The classifier is a prompted Gemini 2.5 Flash with no fine-tuning. It writes a
rationale and gives a 1–5 rating, which is thresholded at 3. [arxiv]

### Results and Evidence Strength

| Concept | Zero-shot → Agile | Manual deliberation | Automated decomposition |
| --- | --- | --- | --- |
| Pay-to-play | F1 0.59 (+11%) | 0.51 (+8%) | 0.53 |
| Healthy food | F1 0.58 (+10%) | 0.79 (−3%) | 0.50 |

[arxiv]

All participants preferred Agile Deliberation. They reported significantly
lower effort and stress than with manual prompt editing. [arxiv][blog]

**Caveats.** The study had only nine participants and 18 sessions, with 200
test images per concept. Concepts were compared between participant groups, so
the comparison relies on relative gain over each group's own zero-shot baseline.
The paper reports the gain over automated decomposition as both 7.5% and 7%.
Read the results as directional, not as an effect size to plan around.

## Lessons From the Paper That Apply to Khoji

These are the paper's findings. [arxiv]

1. **Don't select examples by model uncertainty.** VLM scores are uncalibrated,
   so "near 0.5" doesn't match what humans find ambiguous. Select by semantic
   ambiguity instead. Khoji has already hit this:
   [youtube_label_quality_research.md](youtube_label_quality_research.md) and
   [youtube_bulk_labeling_plan.md](youtube_bulk_labeling_plan.md) record that the
   old `goldish` promotion relied on self-reported model confidence.
2. **Zero-shot classifiers over-include.** They had high recall and low
   precision. This matches the risk of treating teacher agreement as gold.
3. **Deliberation can hurt when zero-shot is already good.** Manual edits
   lowered F1 on "healthy food". Measure the baseline first, and deliberate
   only on classes that fail.
4. **Nearest-neighbour search finds similar items, not borderline ones.**
   Embedding similarity alone does not surface the gray area.
5. **Models fail on degraded inputs,** such as cropped, blurred, or cluttered
   images. Experts often treat these as borderline.
6. **People avoid editing prompts by hand** because they fear regressions
   elsewhere. Automatic, greedy, inspectable prompt updates removed that burden.

## How Khoji Could Use It (Proposals)

Everything below is inference for Khoji, not something the paper tested on audio.

### Where Khoji's concepts are subjective

Khoji's audio decisions are less objective than they look. These are the gray
areas that a written definition has to settle:

- **`audio_kind`** (`kirtan`, `recitation`, `speech`, `instrumental`,
  `uncertain`, and `abstain_no_voice`). Hard cases include:
  - a raagi explaining a line between verses inside a kirtan;
  - simran or Waheguru jaap;
  - Ardaas, the Hukamnama being read, and announcements;
  - dhadi or kavishri;
  - sangat singing along;
  - harmonium alaap over tabla with no words;
  - jaikaras and crowd noise.
- **"Which line is this?"** Hard cases include:
  - a partial tuk sung over and over (for example `ਦੂਜਾ ਨਹੀਂ ਕੋਈ`);
  - the rahao line returning;
  - a *parmaan* quoted from another shabad;
  - the raagi adding words such as `ਜੀਉ`;
  - orthographic variants;
  - a 30-second window that spans several lines.
- **"Should the projector change?"** This is the product version of the line
  question. Does a parmaan switch the screen? Does a two-second fragment? This
  is a venue preference, not ground truth. That makes it the closest match to
  the paper's subjective concepts.

### 1. Scope each concept into a versioned codebook

Write each of the concepts above as an Agile-style definition:

- at most three unit concepts joined by AND/OR;
- positive and negative subconcepts for each unit;
- two or three reference clips per subconcept.

For example, "projector-worthy line" could be defined as:

> (Gurbani is being sung or recited) AND (the line is in the locked shabad OR it
> is a parmaan the venue wants shown)

with negatives such as "raagi's spoken explanation" and "jaikara".

Store this one artifact in the repo and version it. It serves as:

- the labeler guide ([line_labeling.md](line_labeling.md));
- the prompt for the Gemini audio teacher;
- the acceptance policy for the label repair review.

Today these three can drift apart.

### 2. Mine borderline batches from the existing review queue

The 1,498 `human_review` windows and the 122 windows where the shabad assignment
conflicts are the candidate pool, so no new downloads are needed.

1. **Generate borderline queries with an LLM.** Examples: "katha spoken over
   continuing harmonium", "rahao sung with altered words", "parmaan from a
   different ang".
2. **Retrieve over a hybrid signal.** Combine captions or teacher transcripts
   with an audio embedding. The acoustic similarity view in
   [dataset_explorer_prototype.md](dataset_explorer_prototype.md) already has
   one.
3. **Cluster the results.**
4. **Have Gemini write a one-sentence description of each clip,** then pick five
   to eight clips with near-identical descriptions for each batch.

Reviewing one batch should then settle one rule, such as "simran → not a
canonical line", instead of one clip. The repair explorer is the natural UI.

### 3. Spend listening time like the bandit does

Listening is much slower than glancing at an image gallery. Treat each
ambiguity cluster as an arm. Stop serving clusters where the listener and the
model already agree, and keep serving the ones still changing the definition.
This fits the existing rule that human audits measure filter quality and are
not meant to clear the whole queue.

Audio needs some changes to the UI:

- Play short excerpts (about 5–8 s) from inside the 30 s window.
- Show the transcript next to the waveform.
- Allow faster playback.
- Collect a single-tap verdict and an optional reason.

### 4. Update the teacher prompt from feedback, with a held-out guard

Turn listener reasons into M candidate prompt revisions for the audio teacher,
and keep the one that scores best. Show the user the diff. The paper picks on
**all** labels collected so far, which invites overfitting. Khoji should:

- choose on the deliberation labels;
- report on a separate audited set that deliberation never touched;
- record the call count and cost before each paid batch, as the existing plan
  requires.

### 5. Distill, don't serve the prompted model live

The paper's end product is a prompted VLM. Khoji's live projector path needs
low latency and possibly on-device inference, so prompting a large model per
window is the wrong serving shape. Use the deliberated prompt as a better
**teacher**, then train the small head described in
[gurbani_constrained_alignment_plan.md](gurbani_constrained_alignment_plan.md)
on its labels.

### 6. Treat degraded audio as borderline by default

Reverb, crowd noise, a far mic, and clipped broadcast audio are the audio
equivalent of the paper's blurred or occluded images. Include them deliberately
in borderline batches rather than letting the teacher's confidence decide.

## Smallest Useful Experiment

1. Freeze a held-out set of about 100 listener-verified windows for `audio_kind`,
   or for "exact line vs. not". Record the current teacher's zero-shot F1 and
   per-class precision on it.
2. Write a version 0 codebook for that one concept.
3. Run three or four rounds of deliberation, each with one batch of 5–8 clips,
   drawn from `human_review`. Allow about 45 minutes of listening.
4. Re-score the held-out set with the revised prompt.
   - **Success:** precision rises without losing recall, and the codebook
     changes are rules a second listener agrees with.
   - **Failure:** no gain, or a gain that a second listener's labels don't
     reproduce. Lesson 3 predicts this for classes where zero-shot is already
     good.

[code]: https://github.com/google-research/google-research/tree/master/agile_deliberation
[arxiv]: https://arxiv.org/abs/2512.10821
[cvf]: https://openaccess.thecvf.com/content/CVPR2026/papers/Wang_Agile_Deliberation_Concept_Deliberation_for_Subjective_Visual_Classification_CVPR_2026_paper.pdf
[blog]: https://research.google/blog/agile-deliberation-how-ai-helps-humans-define-the-gray-areas/
