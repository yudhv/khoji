# Audio Dataset Explorer Research

Researched: 2026-10-12. Scope: Renumics Spotlight, Panel/HoloViews, FiftyOne, and Label Studio;
official documentation, release metadata, and source only. Playback support below
is verified from documentation/code, **not a local playback test**. Nothing was
installed or executed against Khoji audio. This is research and a proposed UX,
not authorization to replace the labeler or change labels.

## Recommendation

**Spotlight is the best packaged candidate for a bounded, read-only audio dataset
explorer trial. Label Studio is the better dedicated timing-annotation tool.
Deprioritize FiftyOne for this plain MP3/WAV dataset.** This is a workflow-fit
judgment from the capabilities below, not a measured performance ranking.

Spotlight combines an embedding map, filtering, selected-row inspection, and real
audio playback. It does not supply Khoji's complete broadcast timeline,
multi-segment canonical-line navigation, or synchronized full-shabad reader.
Label Studio supplies timed regions but centers work on individual annotation
tasks. FiftyOne has strong linked exploration but lacks a native standalone-audio
media type in the inspected release. [Spotlight map][s-map],
[Spotlight audio implementation][s-audio], [Label Studio audio][l-audio],
[FiftyOne media types][f-media].

## Verified Capabilities and Limits

| Requirement | Renumics Spotlight | FiftyOne | Label Studio Community |
| --- | --- | --- | --- |
| Plain MP3/WAV playback | **Supported path.** `spotlight.Audio` accepts local files/URLs through PyAV; upstream tests include MP3 and WAV. The viewer uses an actual HTML audio element with WaveSurfer, not just an image. Specific codecs/browser compatibility remain untested. [Types][s-types], [tests][s-tests], [player][s-player]. | **Not native standalone audio in v1.22.1.** Core media dispatch has no audio type. Current MCAP support plays PCM/Opus audio streams with waveforms, which is not ordinary MP3/WAV import. The officially listed community Audio Loader converts WAVs to spectrogram images; its documentation does not establish linked audio playback. [Core][f-media], [MCAP][f-multimodal], [loader][f-loader]. | **Supported.** Official import formats explicitly include MP3/WAV; `<Audio>` plays audio and renders a waveform. [Formats][l-import], [audio][l-audio]. |
| Embedding-linked selection and filters | **Yes.** Precomputed embedding columns support UMAP/PCA maps; rectangle/lasso selection selects rows. Inspector consumes selected row indices; selection can become a filter. Cached two-dimensional coordinates can instead drive a scatter plot. [Map][s-map], [selection source][s-selection], [filters][s-filter], [scatter][s-scatter]. | **Yes for supported samples.** Precomputed vectors or manually supplied projections are supported; embedding selections and sample selections are linked. This does not solve the audio-player gap. [Brain][f-brain], [App][f-app]. | Data Manager provides table/task filtering, sorting and saved tabs. **No stock embedding-map-to-audio workflow was established** in the inspected Community documentation; count that as custom integration, not a verified feature. [Data Manager][l-manager]. |
| Timing and waveform annotation | Waveform playback, zoom and a supplied time window are present. In v1.8.2 the stock Audio lens takes one `Window` column and passes `editable={false}`. Docs assign annotation/tagging to Pro. Do not mistake its editing demos for Community functionality or a multi-line timeline. [Audio lens][s-audio], [player][s-player], [edition caveat][s-inspector]. | No verified plain-audio region editor. MCAP offers synchronized timelines; segment embeddings and event/label/embedding-window tracks are Enterprise features, with relevant indexing/embedding prerequisites. Converting broadcasts to MCAP would be a separate engineering project. [MCAP][f-multimodal]. | **Yes.** Audio regions have start/end values in seconds, waveform zoom and labels; Community supports region annotation. The newer advanced transcription interface is separately marked Enterprise. MP3 waveform/timestamp mismatch is a documented troubleshooting case, so verify actual files. [Audio][l-audio], [Community demonstration][l-demo], [troubleshooting][l-trouble]. |
| Existing-label import | Load a dataframe containing text, categorical labels, IDs, paths and cached embeddings. Supply explicit types where ambiguous. Existing segment spans need a deliberate one-window view or separate segment rows; no automatic Khoji manifest/shabad importer was found. [Pandas][s-pandas], [types][s-types], [audio lens][s-audio]. | Python custom import can preserve labels, metadata and custom fields in its database. Audio segment metadata is not thereby a playable/annotatable audio label. [Import][f-import]. | JSON tasks accept `data`, existing `annotations`, and `predictions`. Predictions retain model version and are read-only until copied into annotations; result names/types must match the labeling configuration. No live ASR backend is necessary for cached predictions. [Import][l-import], [predictions][l-predictions]. |

## Licensing and Maintenance

Live GitHub API checks returned `archived=false` and `disabled=false` for all
three repositories. Dates below are UTC; releases are the latest non-prereleases
observed, not promises of future support.

| Project | Open-source license | Release and repository evidence |
| --- | --- | --- |
| Spotlight | [MIT][s-license]; Pro annotation is a separate edition. | [v1.8.2, 2026-08-03][s-release], including lasso selection. Latest default-branch commit observed: `406fc2b`, 2026-10-05, a dependency-update merge. This establishes recent release/repository activity, **not a maintenance SLA**. [Repository API][s-repo], [commit][s-commit]. |
| FiftyOne | [Apache-2.0][f-license]; Enterprise-only features are not implied by that license. | [v1.22.1, 2026-09-29][f-release]. Latest default-branch commit observed: `81e85ef`, 2026-10-09. [Repository API][f-repo], [commit][f-commit]. |
| Label Studio | [Apache-2.0][l-license] for Community; Starter/Enterprise are separate editions. | [1.23.2, 2026-09-29][l-release]; a separate nightly prerelease was published 2026-10-12. Latest default-branch commit observed: `684bf97`, 2026-10-11. [Repository API][l-repo], [nightly][l-nightly], [commit][l-commit]. |

## Local and Private Operation

- **Spotlight:** Python-hosted browser UI defaults to `127.0.0.1`; local file
  references are supported. Crash/performance tracking exists; documented opt-out
  is `SPOTLIGHT_OPT_OUT=true`. [Server defaults][s-server], [tracking][s-readme].
- **FiftyOne:** Local App and database configuration are supported; media remains
  referenced on disk while sample fields are stored in the backing database.
  Anonymous usage tracking defaults on; use `FIFTYONE_DO_NOT_TRACK=true`.
  [Configuration source][f-config], [storage semantics][f-import], [FAQ][f-faq].
- **Label Studio:** Self-hosted local-file serving is supported. Set a narrowly
  scoped `LABEL_STUDIO_LOCAL_FILES_DOCUMENT_ROOT` and enable local serving;
  tasks reference `/data/local-files/?d=...`. Disable usage collection with
  `COLLECT_ANALYTICS=False`. [Local storage][l-local], [security][l-security].

These are private-operation options, not an audited zero-network guarantee.
For a future trial, keep services loopback-only, use local assets/cached vectors,
disable telemetry, and check outbound requests. No configuration was changed here.

## Panel and HoloViews: Custom Linked Views

Panel is the stronger custom-build candidate if stock exploration is insufficient:

- Its Audio pane accepts local files or audio URLs, including MP3/WAV, and exposes
  readable/settable playback time, pause state, and sampling throttle. A local
  path embeds the audio, so use Khoji's existing HTTP audio endpoint for on-demand
  playback instead of embedding a whole broadcast. This is a proposed integration,
  not a measured browser or synchronization result. [Panel Audio][p-audio].
- Tabulator provides selectable rows, filters, sorting and server-side pagination;
  only the current page transfers with remote pagination. Use stable window and
  segment IDs, not transient sorted row positions, when retrieving audit targets.
  [Panel Tabulator][p-table].
- HoloViews/hvPlot can link selections across plots and filter a dataframe with the
  same selection. A rectangle/lasso over a timeline or scatter plot can therefore
  drive the visible clip list. Wiring the chosen clip to audio, full-shabad context,
  and audit actions remains Khoji-specific work. [Linked brushing][p-linked],
  [plot-to-data filtering][p-filter].

This would be a separate Python analyst UI first, not a drop-in component for the
current plain HTML/JavaScript page. Reuse current manifests and review contracts;
do not create another authoritative annotation database. Do not promise precise
word highlighting from a Python playback callback or interpolated caption times.
If adopted, test seek, replay, source changes, and decisions made as playback moves
to the next interval. All highlights must derive from the same playback clock.

## Proposed Khoji Exploration UX

The current repair page navigates windows through a dropdown and previous/next
buttons. Its playback callback marks interval buttons but does not advance the
full-shabad selection. That explains why navigation and audible context still
require separate attention. [Current page code](../web/repair-review.js).

The proposed workflow is **overview -> select a subset -> listen in context ->
record exceptions or an explicit audit decision**. All views share the same IDs:

1. **Recording timeline.** One overview band per broadcast, with separate tracks
   for proposed shabad, line intervals, and review status. Zoom into an interval
   and play with surrounding context. A detailed view puts time horizontally and
   canonical lines vertically, making repeats, gaps, and sudden jumps visible.
   Show missing intervals as gaps; the sampled pilot is not continuous coverage.
2. **Canonical coverage matrix.** Rows are canonical lines and columns are source
   recordings. Cells show proposed/reviewed duration and distinct recording count.
   Selecting a line creates a playlist of its proposed renditions across sources.
   Keep ambiguous IDs explicit rather than treating one text as one unique ID.
3. **Evidence/disagreement view.** Filter changed assignments, caption/teacher
   disagreement, exclusions, timing uncertainty, and audio kind. Display source
   text beside canonical candidates without implying agreement is independent
   verification. Preserve raw evidence and the repair-run version.
4. **Optional embedding map.** One point per consistently defined audio window
   or segment, with colors switchable between source, proposed line, and audit
   result. Clicking or lassoing points updates the same playlist and reader.
   Reuse cached embeddings where compatible; no new model is needed for views 1-3.

The embedding view is a diagnostic, not a labeling oracle. UMAP can distort
density and split genuine clusters. A plausible Khoji-specific failure is grouping
by performer, accompaniment, or room instead of words; test this by changing the
coloring and listening to neighbors. Do not jointly plot unrelated audio/text
vectors as if they shared a metric, or use proposed labels to shape the projection
and then claim separation validates those labels. [UMAP cautions][p-umap].

Keep two audit lanes: a reproducible random/stratified sample for estimating
quality, and targeted suspicious cases for diagnosing failures. Their raw error
rates are not interchangeable. Playback completion is not acceptance, and cluster
selection is not permission to mark a cluster correct. Line identity and timing
remain separate judgments. These are design requirements, not library guarantees.

## Khoji Fit and Bounded Next Step

**Proposed read-only adapter, not an implemented change:** one row per existing
30-second window with stable window/broadcast IDs, broadcast offset, local audio
path, raw caption, cached ASR, candidate canonical line IDs, full canonical shabad
text, ambiguity/quarantine status, and provenance. Keep segment-relative
`start/end` pairs separately; compute broadcast time as window offset plus segment
time. Never flatten a multi-line window into a single supposedly correct label.

Spotlight can inspect imported text beside selected audio, but canonical-ID
resolution, highlighting the currently sounding Gurmukhi line, and moving through
neighboring broadcast windows remain application logic. Its two-column scatter
plot could approximate broadcast-time exploration, **not** a synchronized interval
timeline. Unicode font shaping and long-shabad readability need real-browser
validation. [Inspector][s-inspector], [scatter][s-scatter], [audio lens][s-audio].

For large-dataset exploration, start with a representative bounded subset, then
measure full-manifest memory, initial load, filter/selection latency and audio
startup. Keep audio as file references, not decoded arrays; reuse cached vectors
or coordinates. Spotlight's pandas path is in-memory, and no Khoji-scale benchmark
was performed. FiftyOne's database-backed organization is attractive but does not
justify its audio adaptation cost here. [Pandas][s-pandas], [FiftyOne import][f-import].

Use Label Studio only if selected difficult cases actually need boundary edits:
import machine proposals as `predictions`, preserve original evidence/IDs in task
data, and keep exports separate from authoritative labels. Its task manager is not
evidence of a linked corpus-wide embedding explorer. [Predictions][l-predictions],
[task data][l-import], [Data Manager][l-manager].

**Decision gate:** proceed with Spotlight only if its read-only selected-audio
inspection saves meaningful work without building a second custom reader. Otherwise
compare a Panel-based custom explorer against these verified gaps. No tool here was
validated as an end-to-end replacement for Khoji's desired timeline/map/shabad audit.

The existing pilot has 60 windows and 34 candidate intervals, suitable for a first
usability check. Test that selecting a clip loads its exact audio and Gurmukhi
context, that source and relative timestamps agree, and that no source/audit file
changes during read-only exploration. Scale metadata browsing only after that;
leave audio on disk and fetch the selected clip. [Pilot evidence](cached_label_repair_pilot_20261012.md).

[p-audio]: https://panel.holoviz.org/reference/panes/Audio.html
[p-table]: https://panel.holoviz.org/reference/widgets/Tabulator.html
[p-linked]: https://holoviews.org/user_guide/Linked_Brushing.html
[p-filter]: https://holoviz.org/tutorial/Interlinked_Plots.html
[p-umap]: https://umap-learn.readthedocs.io/en/latest/clustering.html

[s-map]: https://github.com/Renumics/spotlight/blob/main/docs/configure_visualizations/ui_components/similarity_map.md
[s-audio]: https://github.com/Renumics/spotlight/blob/v1.8.2/src/lenses/AudioLens.tsx
[s-types]: https://github.com/Renumics/spotlight/blob/main/docs/loading_data/supported_data_types.md
[s-tests]: https://github.com/Renumics/spotlight/blob/main/tests/integration/media/test_audio.py
[s-player]: https://github.com/Renumics/spotlight/blob/v1.8.2/src/components/shared/AudioViewer/index.tsx
[s-selection]: https://github.com/Renumics/spotlight/blob/v1.8.2/src/widgets/Inspector/DetailsGrid.tsx
[s-filter]: https://github.com/Renumics/spotlight/blob/v1.8.2/docs/configure_visualizations/ui_components/filter_bar.md
[s-scatter]: https://github.com/Renumics/spotlight/blob/main/docs/configure_visualizations/ui_components/scatter_plot.md
[s-inspector]: https://renumics.github.io/spotlight/configure_visualizations/ui_components/inspector_view/
[s-pandas]: https://github.com/Renumics/spotlight/blob/main/docs/loading_data/loading_pandas_data.md
[s-license]: https://github.com/Renumics/spotlight/blob/v1.8.2/LICENSE
[s-release]: https://github.com/Renumics/spotlight/releases/tag/v1.8.2
[s-repo]: https://api.github.com/repos/Renumics/spotlight
[s-commit]: https://github.com/Renumics/spotlight/commit/406fc2b4875ac404e45269a640d63e44f1c7c95b
[s-server]: https://github.com/Renumics/spotlight/blob/v1.8.2/renumics/spotlight/viewer.py
[s-readme]: https://github.com/Renumics/spotlight#usage-tracking
[f-media]: https://github.com/voxel51/fiftyone/blob/v1.22.1/fiftyone/core/media.py
[f-multimodal]: https://docs.voxel51.com/user_guide/multimodal.html
[f-loader]: https://docs.voxel51.com/plugins/plugins_ecosystem/audio_loader.html
[f-brain]: https://docs.voxel51.com/brain/index.html#visualizing-embeddings
[f-app]: https://docs.voxel51.com/user_guide/app.html#embeddings-panel
[f-import]: https://docs.voxel51.com/user_guide/import_datasets.html
[f-license]: https://github.com/voxel51/fiftyone/blob/v1.22.1/LICENSE
[f-release]: https://github.com/voxel51/fiftyone/releases/tag/v1.22.1
[f-repo]: https://api.github.com/repos/voxel51/fiftyone
[f-commit]: https://github.com/voxel51/fiftyone/commit/81e85efba226869543bad2801944c385e1c34268
[f-config]: https://github.com/voxel51/fiftyone/blob/v1.22.1/fiftyone/core/config.py
[f-faq]: https://docs.voxel51.com/faq/#does-fiftyone-track-me
[l-audio]: https://labelstud.io/tags/audio
[l-import]: https://labelstud.io/guide/tasks
[l-manager]: https://labelstud.io/guide/manage_data
[l-demo]: https://labelstud.io/videos/labeling-audio-data-with-label-studio/
[l-trouble]: https://labelstud.io/guide/troubleshooting#Audio-wave-doesnt-match-annotations
[l-predictions]: https://labelstud.io/guide/predictions
[l-license]: https://github.com/HumanSignal/label-studio/blob/1.23.2/LICENSE
[l-release]: https://github.com/HumanSignal/label-studio/releases/tag/1.23.2
[l-repo]: https://api.github.com/repos/HumanSignal/label-studio
[l-nightly]: https://github.com/HumanSignal/label-studio/releases/tag/nightly
[l-commit]: https://github.com/HumanSignal/label-studio/commit/684bf978f8ccf363078368a5859db1c1afc0c57a
[l-local]: https://labelstud.io/guide/storage_local
[l-security]: https://labelstud.io/guide/security
