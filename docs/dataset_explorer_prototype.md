# Dataset Explorer View Comparison

Date: 2026-10-13. Status: local view comparison with inline correction editing;
no winning view chosen yet.
The existing repair audit and labeler remain available and keep their own state.

## Open

- [Timeline](http://127.0.0.1:8766/repair-explorer-prototype.html?run_id=cached_pilot_20261012&variant=timeline)
- [Canonical coverage](http://127.0.0.1:8766/repair-explorer-prototype.html?run_id=cached_pilot_20261012&variant=coverage)
- [Acoustic similarity](http://127.0.0.1:8766/repair-explorer-prototype.html?run_id=cached_pilot_20261012&variant=similarity)

Tabs and the floating bottom switcher select the view without restarting audio.
The URL retains the view, run, and selected window. The original repair audit has
a Dataset views link; Audit this window returns to the exact recording, including
quarantined windows. Exploring alone never writes decisions. Explicit corrections
have their own append-only history, separate from the existing audit form.

## Inline Corrections

Use **Edit label** below the current phrase in any view. The editor opens on the
playing interval (or the selected interval when playback is in a gap). It keeps
the same audio element, pauses auto-next, and offers replay, seeking, and start/end
buttons that capture the playhead. Times are relative to the extracted clip;
the original broadcast offset is retained in every event.

The full canonical shabad is selectable. Search uses the existing full SGGS
corpus search, including first-letter search; selecting a result opens its full
shabad. **Add interval** covers missing labels. Separate assignments are available
for **Outside SGGS** (Ardaas, Dasam Granth, Bhai Gurdas Vaaran, or other),
**Unclear audio**, **Actual Waheguru chanting**, and **Uncertain line**.
Waheguru chanting means the word is actually audible, never a fallback label for
other content. Unclear audio does not assert that Gurbani is absent. Historical
unassigned labels remain ambiguous until explicitly reviewed. These are line-identity labels,
not verbatim transcripts or phoneme/word timestamps.

Saving requires an explicit listening confirmation. Timing verification and
audio kind are independent assessments, not inferred from choosing a line.
The three views apply the saved correction overlay immediately and on reload;
raw captions, cached transcripts, audio, and source proposals are not rewritten.
An edited line has no inherited word highlights because the old caption's word
ranges do not establish alignment for the new line.

### Split and Merge

- Choose the first line, seek to the transition, and use **Split at playhead**.
  Select the right-side line or audio category, then save both parts together.
  **Whole clip** first is useful when repairing sparse proposals for a clip that
  contains multiple lines. It does not change or trim the source audio file.
- The left part ends exactly where the right part starts. A split creates a new
  interval ID; repeated performances can retain the same canonical line on both
  sides. Splits do not generate word alignment or inherit negative examples.
  The right-side timing checkbox does not certify the left-side boundaries.
- **Merge intervals** offers neighboring intervals with the same line/category.
  Different labels must be corrected before merging. An unlabeled gap requires
  explicit confirmation that the same label applies throughout the gap.
- Overlapping labels are never silently erased. Replacement requires explicit
  confirmation and must fully contain every replaced interval. Originals and
  prior corrections remain in the history. The timeline reports unlabeled and
  overlapping seconds; neither is inferred to be silence. Overlapping evidence
  occupies separate visual lanes so every interval remains selectable.
- Split, merge, and overlap replacement each append one atomic history event.
  Undo restores all affected intervals together, unless a later edit touched one
  of them. Window-level revision checks protect against changes in another tab.

The export has separate `examples` (canonical line candidates) and
`category_examples` arrays. Category annotations have no canonical positive,
never automatically become SGGS negatives, and still require admission review.

Every edit appends to ignored
`data/phase1/label_repairs/<run_id>/human_corrections.jsonl`, with:

- Before/after canonical IDs and Gurmukhi snapshots, clip interval, original
  segment, recording/window identity, and broadcast offset.
- Source-audio, repair-manifest, and canonical-corpus hashes.
- Human/proposal-assisted provenance, timestamp, optional note, timing and
  audio-kind assessments, and the previous revision.
- Explicitly rejected previous IDs, only when the user confirms those lines are
  absent throughout the corrected interval.

**Edit history / Undo edit** appends a restoration event instead of deleting
history. Stale concurrent drafts return HTTP 409 rather than overwriting another
edit. Retries reuse an event ID; process/thread locking and flushed writes guard
the append log. Source audio and manifest hashes are verified before each write.
The local server retains its existing trust boundary; this is not a multi-user
authenticated annotation service.

**Corrections** in the header downloads candidate examples via
`GET /api/repair-correction-examples?run_id=...`. Each current line correction
includes a positive canonical identity, exact audio span, lineage, and optional
explicit negatives. Replacing a label alone does **not** make the previous ID a
negative. Canonically identical text at different IDs cannot form a negative
pair. Superseded edits, undone edits, and uncertain/unassigned intervals are not
exported as positives. Undo conservatively excludes the restored interval from
the candidate export until explicitly reconfirmed, even if it restores an older
human correction.

Exports are candidates, **not admitted training data or gold evaluation labels**.
Training admission still needs timing/scope review, overlap/contradiction checks,
and recording-disjoint splits. Proposal-assisted annotations are not independent
gold. No existing training manifests or legacy audit decisions are modified.

## Views

1. Timeline: six recording rows, with real sampled windows at broadcast offsets.
   Zoom or box-select a region to build a playlist. A selected-window detail puts
   canonical lines vertically and caption-estimated phrase intervals horizontally.
   Gaps are not filled. They mean unsampled/unmapped audio, not verified silence.
2. Coverage: candidate canonical lines against recordings. Cells show estimated
   duration; dashed amber cells retain ID ambiguity. Selecting a row or cell
   creates a playlist of its candidate renditions. Durations attached to ambiguous
   IDs are alternatives, not additive independent training hours.
3. Similarity: label-free acoustic feature PCA for the same 60 windows, colored by
   source or status. Box/lasso selection builds a playlist; clicking a dot queues
   it and its nearest available acoustic neighbors. Neighbors use standardized
   full-dimensional feature distance, not distance on the 2D projection.

The similarity view uses the repository's existing 167-dimensional log-mel summary
extractor, standardized over this pilot, then NumPy SVD/PCA. It is **not** an
EmbeddingGemma projection: cached model embeddings belong to different audio
examples. No new model inference, paid calls, or fabricated coordinates were used.
It can expose acoustic patterns but cannot establish Gurbani identity.

One audio element drives the waveform, active phrase, full-shabad highlight, and
interval cursor. Supported words are highlighted together within a caption-estimated
span; these are not measured word timestamps. Line identity, timing validity, and
human review status remain separate. Auto-next never accepts labels.

## Run and Rebuild

Use the existing Khoji server (already running locally at implementation time):

```sh
PYTHONPATH=src .venv/bin/python -m khoji serve --corpus data/shabados/sggs.jsonl --host 127.0.0.1 --port 8766
```

The editor adds correction/state/export and canonical-shabad routes; restart the
server after backend changes. Build/rebuild local audio assets with:

```sh
PYTHONPATH=src .venv/bin/python scripts/prepare_explorer_prototype.py --run cached_pilot_20261012
```

This requires the existing NumPy/ffmpeg environment. It checks source audio hashes,
produces waveform envelopes and PCA coordinates under ignored `web/explorer-cache/`,
and reuses them when manifest, builder, and feature-code hashes match. It never
changes source manifests/audio or audit files. The browser rejects mismatched
manifest/audio hashes. Timeline and coverage can still run without map assets.

Plotly Basic 2.35.2 and Lucide 0.468.0 are bundled locally with licenses in
`web/vendor/`. No CDN connection is required at runtime. This intentionally reuses
the existing browser/server stack instead of installing three separate Python UIs.

## Verification

`tests/repair_explorer.browser.cjs` runs against the real local API and audio,
covering 1440x1000 and 390x844 layouts, all three views, one shared player,
playback-preserving view changes, playback-driven canonical line changes,
unmapped gaps, interval looping, auto-next, coverage playlists, map neighbors,
desktop box selection, filters, exact audit navigation, and nonblank waveform
pixels. It verifies zero mutation requests and unchanged repair JSON/JSONL files.
Screenshots and results are local artifacts under `.tmp/explorer-*`.

`tests/test_label_corrections.py` adds storage and HTTP checks for canonical
validation, immutable source evidence, idempotency, concurrent edits, undo,
timestamp bounds, source hashes, explicit negatives, equivalent text protection,
unknowns, and current-only export.
It also covers atomic split/merge/undo, gap confirmation, overlap replacement,
later-child-edit conflicts, category validation and non-positive exports.

`tests/repair_editor.browser.cjs` starts a disposable server using real read-only
audio and a small real canonical corpus. All writes go to a temporary directory,
never the user's pilot. It tests search/full-shabad selection, shared playback,
playhead-based timestamps, saving/reloading, coverage updates, export, undo,
cancel, lost-response retries, stale drafts, and new unknown intervals. It checks
desktop/phone layouts and unchanged real pilot JSON/JSONL hashes.
The tests also reproduce the 00:19 split on a disposable copy of the user's
30-second example, verify playback changes between its two lines, and exercise
same-label merge, gap confirmation, and every requested category.

## Joined-Word Repair Replay

`cached-phrase-v2-spacing` tolerates spacing differences between caption/teacher
tokens and canonical words. It retains the existing final-short-vowel relaxation
only at canonical word boundaries, with at least three distinct canonical words
supported by both evidence streams. Internal/long vowels and aspiration remain
significant. All alternative canonical/source identities are retained.

Canonical ranges and evidence-token ranges are tracked separately: a joined
caption token does not acquire fabricated per-word times. Repeated phrases are
kept as separate observed occurrences. This is text agreement, not proof that
the acoustic label or caption timing is correct.

Replay the cached pilot into a **new** immutable run:

```sh
PYTHONPATH=src .venv/bin/python scripts/repair_cached_labels.py --output data/phase1/label_repairs/cached_joined_words_20261013
PYTHONPATH=src .venv/bin/python scripts/prepare_explorer_prototype.py --run cached_joined_words_20261013
```

The 2026-10-13 replay produced 43 SGGS candidate intervals (formerly 34), including
the previously missed `SGGS:BSXZ` refrain in `7wlNZ3VCSWQ:3600.000-3630.000`.
It retained caption timing conflicts, including overlapping refrain proposals
and the premature 16.079s caption boundary for `SGGS:NPTC`. The user's approximately
19s transition remains a human observation to audit, not an automatic timing fix.
No paid calls, training admission, or automatic gold labels were created.
Original pilot files and user corrections are unchanged; corrections are not
silently transferred to changed proposal IDs.

[Open the separate replay](http://127.0.0.1:8766/repair-explorer-prototype.html?run_id=cached_joined_words_20261013&variant=timeline&window_id=7wlNZ3VCSWQ%3A3600.000-3630.000).

```sh
PYTHONPATH=src .venv/bin/python -m unittest discover -s tests -p 'test_label*py'
NODE_PATH=/Users/yuvi/.cache/codex-runtimes/codex-primary-runtime/dependencies/node/node_modules node tests/repair_editor.browser.cjs
```

Browser checks validate behavior, not audible label correctness. Phone-sized
Chromium is not a physical iPhone Safari test. The pilot is a diagnostic sample,
not full corpus coverage.

This comparison is deliberately uncommitted while the user chooses a view.
After a choice, keep the validated design in the app and archive the alternatives
separately; do not treat the preview as the final annotation system.
