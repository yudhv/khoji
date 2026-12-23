# Cached Label Repair Pilot

Date: 2026-10-12. Status: machine proposal generation and software verification
complete; listener audit pending. No new paid calls, training, commit or push.

## Result

The fixed sample contains 60 thirty-second windows from six downloaded SGPC
broadcasts. It was selected before this repair, balanced across the five legacy
decision strata, not chosen for successful matches. It is a diagnostic sample,
not an unbiased estimate of yield across the full 51-hour pool.

| Result | Count |
| --- | ---: |
| Windows with SGGS proposals | 15 |
| Windows quarantined | 45 |
| Single-line-ID candidate intervals | 23 |
| Intervals retaining multiple text-equivalent IDs | 11 |
| Caption-estimated seconds covered by those 34 intervals | 159.994 |
| Other-source diagnostic intervals, not SGGS positives | 22 |
| Ambiguous-line intervals | 9 |
| Ambiguous-source intervals | 3 |

The 34 SGGS candidate intervals compare with old assignments as follows:
12 unchanged; 9 newly recovered where no previous ID was present; 7 narrowed
candidate sets; 4 replacements with disjoint IDs; 2 expanded/changed candidate
sets. Thus **22 changed assignments is not 22 demonstrated corrected errors**.
Old timing/proposal snapshots and candidate sets are retained per interval.

Among quarantined windows, 15 have old no-lexical-audio predictions, 12 have no
cached teacher, 11 have no shared distinctive phrase, and 7 only have ambiguous
or out-of-scope matches. These are automatic dispositions, not a 45-item manual
labeling assignment. No-voice predictions are not verified negative examples.

## Repair Method

1. Read the immutable sample packets, raw Punjabi JSON3 captions, cached Gemini
   results and the canonical Gurmukhi corpus. Verify the cached transcript against
   the historical manifest after the existing token normalization. Validate each
   clip's checksum and independently probe its duration with ffprobe.
2. Require a shared contiguous phrase of at least three distinct words in both
   the captions and cached audio transcript. Only final historical short vowels
   are relaxed; internal/long vowels, aspiration and nasal distinctions remain.
   This intentionally sacrifices recall rather than guessing broad substitutions.
3. Retrieve against all canonical sources to expose ambiguity. Non-SGGS results
   are diagnostic only. Full lines are context for the proposed line ID, never
   claims that the entire canonical sentence was heard.
4. Use up to 90 seconds of neighboring evidence only to resolve an existing tie,
   requiring two distinct windows with agreeing caption/audio anchors. Conflicting
   neighboring shabads prevent that tie-break. Do not overwrite a direct anchor
   merely because nearby audio belonged to another shabad.
5. Preserve repeated caption phrases as separate proposed intervals. Do not fill
   unmatched words or gaps. The transcript has no word timestamps, so repeated
   occurrences and their exact audio positions still need a timing check.
6. Save a new versioned run. Do not invoke the old `apply_transcriptions.py`
   auto-correction path or append machine decisions to human reviews.

The archived teacher identifies itself as `gemini-3.1-flash-lite`; an immutable
model revision was not recorded by the older run. Teacher self-confidence and
old `goldish` classifications are not acceptance criteria in this pilot.

## Audit

Start the regular local server from the repository if it is not already running:

```sh
PYTHONPATH=src .venv/bin/python -m khoji serve \
  --corpus data/shabados/sggs.jsonl --host 127.0.0.1 --port 8766
```

Open [Repair audit](http://127.0.0.1:8766/repair-review?run_id=cached_pilot_20261012).
The same destination is linked from the existing labeler.

- Start with **Proposed lines**: 15 audio windows containing 34 candidate intervals.
- Play a window before revealing proposals, then select an interval to seek to
  its estimated start. Read the active line in full-shabad context. Source
  transcripts are available separately for comparison.
- Record line correct/wrong/uncertain. Timing and kirtan/recitation/speech kind
  are separate judgments; leave them unassessed when unsure.
- Use **Excluded windows** for a small spot-check of rejected material. A
  plausible exclusion is not a verified silence or out-of-scope training label.
- Audit events persist in `human_audit.jsonl` inside this repair run. A retry
  with the same event ID is idempotent; later judgments remain append-only.
  Original labeler corrections and source proposals are unchanged.

These are proposal-assisted audits. Even accepted labels are not automatically
exported as independent gold evaluation data. A blinded, untouched recording
sample is still needed for final evaluation. No simulated browser-test judgment
was saved as a human response.

## Evidence and Reproduction

Primary local artifacts (ignored by Git):

- [Repair windows](../data/phase1/label_repairs/cached_pilot_20261012/repair_windows.jsonl)
- [Proposed intervals](../data/phase1/label_repairs/cached_pilot_20261012/proposed_line_segments.jsonl)
- [Initial summary and source checksums](../data/phase1/label_repairs/cached_pilot_20261012/repair_summary.json)
- [Replay verification, including existing TSV labels](../data/phase1/label_repairs/cached_pilot_20261012/replay_verification.json)
- [Unsubmitted Gemini follow-up queue](../data/phase1/label_repairs/cached_pilot_20261012/gemini_followup_queue.jsonl)

```sh
PYTHONPATH=src .venv/bin/python scripts/repair_cached_labels.py \
  --output data/phase1/label_repairs/a_new_run_name
PYTHONPATH=src .venv/bin/python -m unittest discover -s tests -v
```

The command refuses existing output directories. Rerunning in a fresh directory
reproduced `repair_windows.jsonl` byte-for-byte, SHA-256
`f1d84461a44898c756e27fcdda07b6ea8feeaf233513eb654dfeb26f4baabe42`.
Replay checksums include the repair implementation, tokenizer/parser, all source
inputs, original JSONL reviews/manifest, existing TSV labels and the 60 audio clips.
None of those source files changed during replay.

Verification performed:

- All 133 existing/new Python tests passed, including 20 new repair/audit tests.
- The pre-existing corpus validator loaded 5,549 shabads successfully.
- All 60 selected audio files passed checksum and ffprobe duration checks.
- Live HTTP tests covered read/write routes, range-based audio seeking, saved
  review retrieval, stale manifests, path rejection and idempotent writes.
- Browser tests at 1440x1000 and 390x844 exercised real audio decoding/playback,
  interval seeking, source changes, queues, audit request shape and absence of
  horizontal overflow. Screenshots were inspected. This is not a physical iPhone
  test. Browser save requests were mocked; persistent writes were tested only in
  temporary fixtures. Run `tests/repair_review.browser.cjs` with Playwright on
  `NODE_PATH` and an installed Chrome, or set `KHOJI_BROWSER_CHANNEL`.

Tests establish software behavior, **not audible line accuracy**. No new
acoustic alignment was run. Caption timing may lag, and shared teacher/caption
errors remain possible. SGGS text membership does not establish that a segment
is sung kirtan rather than paath, speech or a broadcast transition. All proposal
rows remain ineligible for training/gold export until the appropriate gate.

## Next

Use the small audit to characterize identity errors and timing offsets. In
parallel, prepare a bounded Gemini pass for unjudged/conflicting audio, plus a
sample of agreements and no-voice cases. Do not spend uniformly on known
out-of-scope material or demand that the user adjudicate every quarantine.
Before scaling, evaluate candidate repair yield, kirtan coverage and timing
quality separately, then export conservative line interiors and reserve whole
recording dates for an untouched test set.
