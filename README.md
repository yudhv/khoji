# Khoji

Khoji is a small MVP for the first two pieces of a real-time kirtan identification system:

1. Find the most likely shabad.
2. Given that shabad, find the most likely current line/tuk.

The current implementation is intentionally dependency-light. It works over a canonical shabad/line corpus and a text query, such as an ASR hypothesis, manual transcript, or future phonetic decoder output. The audio model is not included yet; the point of this repo is to make the shabad-first, line-second retrieval path concrete and testable before adding streaming audio.

## Quick Start

From the repo root:

```bash
PYTHONPATH=src python3 -m khoji validate-corpus --corpus data/sample/shabads.jsonl
PYTHONPATH=src python3 -m khoji identify --query "kahe re ban khojan jai"
PYTHONPATH=src python3 -m khoji identify --query "sochai soch na hovai je sochi lakh vaar" --json
```

Run tests:

```bash
PYTHONPATH=src python3 -m unittest discover -s tests -v
```

## Corpus Format

Khoji reads JSON or JSONL. Each shabad record contains metadata and ordered line records:

```json
{
  "shabad_id": "sample_kahe_re_ban",
  "title": "Kahe Re Ban Khojan Jaai",
  "ang": 684,
  "raag": "Dhanasri",
  "lines": [
    {
      "line_id": "kahe_re_ban_001",
      "order": 1,
      "gurmukhi": "ਕਾਹੇ ਰੇ ਬਨ ਖੋਜਨ ਜਾਈ ॥",
      "transliteration": "kahe re ban khojan jai"
    }
  ]
}
```

The checked-in sample corpus is only a development fixture, not an authoritative Guru Granth Sahib database. Replace it with a licensed/canonical source before serious experiments.

## Shabad OS Corpus

Khoji's first real corpus path is the stable Shabad OS database release `4.8.7`.
The SQLite file is large, so it is downloaded locally and ignored by Git.

```bash
python3 scripts/download_shabados_db.py
PYTHONPATH=src python3 -m khoji shabados-info --db data/shabados/database.sqlite
PYTHONPATH=src python3 -m khoji export-shabados \
  --db data/shabados/database.sqlite \
  --output data/shabados/sggs.jsonl
PYTHONPATH=src python3 -m khoji compile-gurmukhi-units \
  --corpus data/shabados/sggs.jsonl \
  --output data/derived/sggs_gurmukhi_units.jsonl
PYTHONPATH=src python3 -m khoji lookup-canonical \
  --units data/derived/sggs_gurmukhi_units.jsonl \
  --phrase "ਕਾਹੇ ਰੇ ਬਨ" \
  --json
PYTHONPATH=src python3 -m khoji identify \
  --corpus data/shabados/sggs.jsonl \
  --query "kahe re ban khojan jai"
```

By default the export uses:

- Source: `Sri Guru Granth Sahib Ji`
- Transliteration language: `English`
- Translation sources: `Dr. Sant Singh Khalsa` and `Prof. Sahib Singh`

The stable Shabad OS 4.x database stores the primary Gurmukhi field in its historical database encoding, while the Latin transliteration and translations are directly usable for retrieval. The newer Shabad OS 5.x prerelease has a different asset schema with Unicode primary lines; support for that schema should be added as a separate importer after we decide how to merge it with the 4.x transliteration tables.

The `compile-gurmukhi-units` command creates the model-facing artifact for the
Gurbani-constrained alignment track. It converts the legacy Shabad OS Gurmukhi
field into Unicode Gurmukhi, removes punctuation from the normalized unit stream,
emits word and initial akhar units, and leaves transliterations/translations out
of `data/derived/sggs_gurmukhi_units.jsonl`.

The `lookup-canonical` command exercises the deterministic Unicode Gurmukhi
index used by the constrained alignment track. It accepts Unicode Gurmukhi line
or phrase queries and returns canonical shabad, line, and word-range positions.

## Phase 1 Audio MVP

Phase 1 proves the full local loop:

```text
audio clip -> benchmark transcript baseline -> Khoji retrieval -> HTML reader
```

Create the ignored local benchmark fixtures:

```bash
PYTHONPATH=src python3 scripts/create_phase1_benchmark.py \
  --corpus data/shabados/sggs.jsonl \
  --output-dir data/phase1/benchmark
```

Evaluate the benchmark:

```bash
PYTHONPATH=src python3 -m khoji evaluate-benchmark \
  --corpus data/shabados/sggs.jsonl \
  --manifest data/phase1/benchmark/manifest.jsonl \
  --json
```

Run the local app:

```bash
PYTHONPATH=src python3 -m khoji serve \
  --corpus data/shabados/sggs.jsonl \
  --manifest data/phase1/benchmark/manifest.jsonl
```

Then open `http://127.0.0.1:8765`.

The Phase 1 model is intentionally a benchmark harness, not the final audio model. It matches a known audio fixture by SHA-256, uses that fixture's transcript as the local baseline, and then runs the normal Khoji shabad-first/line-second retrieval. Unknown audio returns `unknown` instead of forcing a match. This gives us a working API, UI, evaluation loop, and data contract that can later swap in ASR, audio embeddings, source separation, or fine-tuned models.

The generated WAV files from `create_phase1_benchmark.py` are smoke-test fixtures only. They are not training data. Put real recordings under ignored local data and register them separately:

```bash
PYTHONPATH=src python3 scripts/register_phase1_recording.py \
  --audio data/phase1/benchmark/audio/kahe.mp3 \
  --recording-id kahe_re_ban_full_001 \
  --query "kahe re ban khojan jai" \
  --notes "Full vocal recording of Kahe Re Ban Khojan Jaayi"
```

That writes `data/phase1/recordings/manifest.jsonl` with shabad-level metadata, duration, and hash. Line-level training still needs a separate timestamp file before the recording can supervise current-line prediction.

Create a fillable line timestamp template for a recording:

```bash
PYTHONPATH=src python3 -m khoji create-line-label-template \
  --corpus data/shabados/sggs.jsonl \
  --recording-id kahe_re_ban_full_001 \
  --shabad-id SGGS:DSB \
  --audio-path ../benchmark/audio/kahe.mp3
```

This writes `data/phase1/recordings/kahe_re_ban_full_001.line_labels.tsv`.
See `docs/line_labeling.md` for the column guide.

For faster manual labeling, run the browser labeler:

```bash
PYTHONPATH=src python3 -m khoji serve \
  --corpus data/shabados/sggs.jsonl \
  --recordings data/phase1/recordings/manifest.jsonl
```

Then open `http://127.0.0.1:8765/labeler?recording_id=kahe_re_ban_full_001`.
Play the recording and click the current shabad line. Each click closes the
previous segment and starts the selected line at the current audio time. `Finish`
closes the final segment; `Reset` clears the generated TSV.

The labeler can also upload a new local media file with `Add media`. Uploaded
recordings are saved under ignored local data and added to the recording
manifest automatically. The search box queries the full Shabad OS SGGS corpus;
after you click a search result, the picker switches to that full shabad so
nearby lines can be labeled without another search.

The same labeler can review imported timestamp labels. During playback, any
existing label row whose `start_s`/`end_s` contains the current audio time is
highlighted in both the shabad line list and the recorded-segments panel. Click a
segment to seek to its start, or click a different shabad line at the current
time to correct the TSV.

Import a small batch of timestamped Hugging Face caption clips into the labeler:

```bash
curl -L --fail --continue-at - --create-dirs \
  -o /Volumes/Yuvi/khoji/hf-datasets/surindersinghssj/gurbani-kirtan-yt-captions-300h-canonical/data/train-00000-of-00129.parquet \
  'https://huggingface.co/datasets/surindersinghssj/gurbani-kirtan-yt-captions-300h-canonical/resolve/main/data/train-00000-of-00129.parquet?download=true'

PYTHONPATH=src uv run --python 3.11 --with pyarrow \
  python scripts/import_hf_labeled_dataset.py \
  --dataset surindersinghssj/gurbani-kirtan-yt-captions-300h-canonical \
  --parquet /Volumes/Yuvi/khoji/hf-datasets/surindersinghssj/gurbani-kirtan-yt-captions-300h-canonical/data/train-00000-of-00129.parquet \
  --limit 30 \
  --min-match-score 0.99 \
  --corpus data/shabados/sggs.jsonl \
  --recordings data/phase1/recordings/manifest.jsonl
```

Use `--offset` and `--limit` to pull a different slice from the same parquet
shard. The importer extracts the embedded audio bytes into
`data/phase1/recordings/audio/`, writes one prefilled `.line_labels.tsv` per
imported clip, and registers each clip in the recording manifest. It can also
read directly from the Hugging Face rows API:

```bash
PYTHONPATH=src python3 scripts/import_hf_labeled_dataset.py \
  --dataset surindersinghssj/gurbani-kirtan-yt-captions-300h-canonical \
  --limit 30 \
  --min-match-score 0.99 \
  --corpus data/shabados/sggs.jsonl \
  --recordings data/phase1/recordings/manifest.jsonl
```

By default the importer targets `surindersinghssj/gurbani-kirtan-dataset-v2`;
if Hugging Face returns an auth error, set `HF_TOKEN` and retry.

Run the full-corpus canonical retrieval harness after importing clips and
creating a held-out-video split:

```bash
PYTHONPATH=src uv run --with numpy \
  python scripts/evaluate_full_corpus_canonical_retrieval.py \
  --units data/derived/sggs_gurmukhi_units.jsonl \
  --recordings data/phase1/recordings/manifest.jsonl \
  --split-file data/phase1/splits/hf_canonical_video_split.json
```

This writes ignored local artifacts under `data/phase1/eval/`:

- `full_corpus_audio_features.npz`
- `full_corpus_canonical_retrieval_report.json`
- `full_corpus_canonical_retrieval_report.md`

The report evaluates every held-out audio span against the complete canonical
SGGS Gurmukhi line target table, not only against line IDs seen in training. It
always separates seen-line held-out-video metrics from unseen-line / zero-shot
full-corpus retrieval metrics.

### YouTube Caption-Teacher Review

Queue YouTube videos for noisy caption-teacher ingestion in:

```text
data/youtube_caption_teacher_urls.txt
```

Then download audio, fetch Punjabi `json3` auto-captions, parse token timings,
and sanitize each caption token against the canonical SGGS Gurmukhi units:

```bash
PYTHONPATH=src python3 scripts/ingest_youtube_caption_teacher.py \
  --url-file data/youtube_caption_teacher_urls.txt \
  --units data/derived/sggs_gurmukhi_units.jsonl \
  --recordings data/phase1/recordings/manifest.jsonl
```

For each video, the script writes ignored local artifacts under
`data/phase1/youtube_caption_teacher/<video_id>/`:

- `audio.<ext>`
- `captions.pa-orig.json3` and/or `captions.pa.json3`
- `caption_tokens.jsonl`
- `canonical_alignment_proposals.jsonl`
- `summary.json`
- `summary.md`

It also registers the downloaded audio in the recording manifest as a review
recording. Open the labeler with that `recording_id` to play the YouTube audio
and review the raw caption tokens against canonical SGGS text. The token-level
sanitizer keeps the YouTube token timing and word boundaries, while the mobile
review queue derives phrase-level proposals from whole caption events. Phrase
proposals search the full SGGS corpus first; nearby shabad context is only a
soft scoring bonus so inserted lines from outside the locally dominant shabad can
still win. These are review proposals only, not human gold labels.

### SGPC Harmandir Sahib Kirtan Source

Khoji has a source-specific wrapper for SGPC Sri Amritsar / Harmandir Sahib
livestream replays. This is the preferred in-domain data path for the first
serious kirtan model because it gives us a recurring source, consistent audio
conditions, Punjabi YouTube captions, and future livestreams for held-out
evaluation.

Queue source URLs in:

```text
data/sgpc_harmandir_sahib_urls.txt
```

Scan queued URLs without downloading audio:

```bash
PYTHONPATH=src python3 scripts/ingest_sgpc_harmandir_sahib.py \
  --metadata-only
```

The scanner writes a local source manifest under
`data/phase1/sgpc_harmandir_sahib/source_manifest.jsonl`. It accepts SGPC
`Gurbani Kirtan` videos with Punjabi auto-captions, rejects katha/discourse
titles, and marks ambiguous items for review.

Optionally discover recent channel entries before scanning:

```bash
PYTHONPATH=src python3 scripts/ingest_sgpc_harmandir_sahib.py \
  --discover-limit 25 \
  --metadata-only
```

Ingest accepted kirtan videos through the caption-teacher path:

```bash
PYTHONPATH=src python3 scripts/ingest_sgpc_harmandir_sahib.py \
  --limit 1 \
  --units data/derived/sggs_gurmukhi_units.jsonl \
  --recordings data/phase1/recordings/manifest.jsonl
```

After ingestion, start the labeler and pick the `SGPC` recording from the sample
selector:

```bash
PYTHONPATH=src python3 -m khoji serve \
  --corpus data/shabados/sggs.jsonl \
  --recordings data/phase1/recordings/manifest.jsonl
```

Use whole-video/date splits for model evaluation. Random clip splits leak too
much from a long livestream and will overstate quality.

For iPhone review over Tailscale, bind the local server to this Mac's Tailscale
IP and open the mobile review page from Safari:

```bash
TAILSCALE_IP="$(tailscale ip -4)"
PYTHONPATH=src python3 -m khoji serve \
  --corpus data/shabados/sggs.jsonl \
  --recordings data/phase1/recordings/manifest.jsonl \
  --host "$TAILSCALE_IP" \
  --port 8766
```

Then open:

```text
http://<tailscale-ip>:8766/mobile-review
```

The mobile review page streams the registered recording via
`/api/recording-audio`, jumps proposal-by-proposal through the sanitized Punjabi
caption artifacts, defaults to an `Unreviewed only` queue for daily phone review,
can switch back to `All proposals` for audits, and writes review decisions to
`data/phase1/recordings/<recording_id>.caption_reviews.jsonl`. These mobile
reviews are a safe audit log; they do not directly rewrite the sequential
`.line_labels.tsv` file while you are jumping around a long recording.
An accidental phone tap can be reversed with `Undo`, which appends an `unreview`
event and returns the proposal to the unreviewed queue without deleting audit
history.

The mobile endpoint intentionally pages caption proposals and omits the large
desktop summary payload. The mobile audio element also uses `preload="none"` so a
long SGPC replay is not fetched just by opening the page; playback and scrubbing
use the byte-range capable `/api/recording-audio` route. The `Play Clip` button
uses `/api/proposal-audio` to generate a short MP3 excerpt around the current
proposal, which is faster on iPhone than repeatedly seeking inside a multi-hour
recording. The full recording player remains visible as a fallback for manual
scrubbing.

For mobile review, Khoji now prefers phrase-level caption proposals derived from
whole YouTube caption events instead of isolated caption words. This avoids
surfacing misleading one-word anchors such as common `ਹੈ` / `ਨ` matches as
training-safe labels. Phrase proposals are matched against the full SGGS corpus,
then softly scored with nearby shabad context and cached beside the caption
artifacts as `caption_phrase_proposals.v3.jsonl`.

### Surt ASR Baseline

Khoji can also use `surindersinghssj/surt-small-v3` as an optional ASR fallback for audio that is not in the Phase 1 manifest. This keeps the benchmark path deterministic while allowing arbitrary vocal audio to be transcribed and queried against the complete Shabad OS corpus.

Install the optional ASR stack:

```bash
python3 -m pip install -e '.[asr]'
```

Run `kahe.mp3` through Surt, then retrieve from the full Shabad OS export:

```bash
PYTHONPATH=src python3 -m khoji identify-audio \
  --corpus data/shabados/sggs.jsonl \
  --audio data/phase1/benchmark/audio/kahe.mp3 \
  --asr-model surt-small-v3 \
  --json
```

For line-position experiments, query a shorter window instead of the whole recording:

```bash
PYTHONPATH=src python3 -m khoji identify-audio \
  --corpus data/shabados/sggs.jsonl \
  --audio data/phase1/benchmark/audio/kahe.mp3 \
  --asr-model surt-small-v3 \
  --start-s 60 \
  --duration-s 20
```

Run the HTML app with ASR enabled for uploads and mic chunks:

```bash
PYTHONPATH=src python3 -m khoji serve \
  --corpus data/shabados/sggs.jsonl \
  --manifest data/phase1/benchmark/manifest.jsonl \
  --asr-model surt-small-v3
```

The response includes the raw ASR transcript under `asr.text`, then the usual `top_shabads`, `top_lines`, active line, context lines, and active-line-only translation. `ffmpeg` must be available on PATH because Khoji normalizes uploaded audio to 16 kHz mono WAV before transcription.

To evaluate Surt windows against a manually labeled recording, use
`scripts/evaluate_surt_alignment.py`. The first Kahe results and the current
recommended 12-second/5-second rolling setup are recorded in
`docs/surt_alignment.md`.

## Phase 2 Live Chunk MVP

The same server also exposes live chunking:

```text
rolling browser mic window -> POST /api/live-chunk -> sequence smoother -> reader response
```

The browser records two-second chunks, keeps the latest five chunks as an 8-10 second rolling window, and posts that window with a `session_id`. The server keeps one smoother per session. The smoother accepts same-line, next-line, rahao/refrain, and small backward movements; it holds the previous accepted line through one-off shabad jumps and returns `unknown` for audio chunks that are not recognized by the current Phase 1 benchmark harness.

You can smoke-test the live API with a generated fixture:

```bash
curl -F session_id=demo \
  -F translation_language=Punjabi \
  -F audio=@data/phase1/benchmark/audio/kahe_re_ban_kirtan_001.wav \
  http://127.0.0.1:8765/api/live-chunk
```

## How It Works

The MVP uses character n-gram TF-IDF retrieval:

```text
query text
  -> normalize
  -> rank shabad documents
  -> take best shabad
  -> rank only that shabad's lines
  -> return shabad candidates + current line candidates
```

This is a baseline, not the final model. It gives the project a stable interface for the future audio side:

```text
kirtan audio -> ASR/phonetic/audio encoder output -> Khoji shabad + line retrieval
```

## Next Work

- Replace `data/sample/shabads.jsonl` with a complete canonical corpus.
- Add recording-level labels: `recording -> shabad_id`.
- Add a pretrained audio/speech encoder that emits text, phonetic tokens, or embeddings.
- Evaluate top-1/top-5 shabad accuracy.
- Add line timestamps for a small subset and compare line-ranking quality.
- Add sequence smoothing for live tracking.
