from __future__ import annotations

import json
import os
import re
import shutil
import urllib.parse
import urllib.request
from urllib.error import HTTPError
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .corpus import load_shabads
from .line_labels import format_seconds, write_line_label_rows
from .models import Line, Shabad
from .recordings import register_recording


DEFAULT_DATASET = "surindersinghssj/gurbani-kirtan-dataset-v2"
FALLBACK_DATASET = "surindersinghssj/gurbani-kirtan-yt-captions-300h-canonical"
DATASETS_ROWS_URL = "https://datasets-server.huggingface.co/rows"
HF_RESOLVE_URL = "https://huggingface.co/datasets/{dataset}/resolve/main/{path}"


@dataclass(frozen=True)
class CorpusLookup:
    shabads_by_id: dict[str, Shabad]
    shabads_by_original_id: dict[str, Shabad]
    lines_by_id: dict[str, tuple[Shabad, Line]]
    lines_by_original_id: dict[str, tuple[Shabad, Line]]


@dataclass(frozen=True)
class ImportedDatasetSummary:
    dataset: str
    split: str
    offset: int
    requested: int
    imported: int
    skipped: int
    manifest_path: Path
    recording_ids: list[str]


def import_hf_labeled_audio(
    *,
    dataset: str,
    corpus_path: str | Path,
    recording_manifest_path: str | Path,
    split: str = "train",
    config: str = "default",
    offset: int = 0,
    limit: int = 20,
    min_match_score: float = 0.95,
    single_line_only: bool = True,
    force: bool = False,
) -> ImportedDatasetSummary:
    if limit < 1:
        raise ValueError("limit must be >= 1")

    manifest_path = Path(recording_manifest_path)
    manifest_path.parent.mkdir(parents=True, exist_ok=True)
    lookup = build_corpus_lookup(corpus_path)
    payload = fetch_dataset_rows(
        dataset=dataset,
        config=config,
        split=split,
        offset=offset,
        length=limit,
    )

    recording_ids: list[str] = []
    skipped = 0
    for item in payload.get("rows", []):
        row = dict(item.get("row") or {})
        candidate = _row_to_import_candidate(
            row,
            dataset=dataset,
            split=split,
            lookup=lookup,
            min_match_score=min_match_score,
            single_line_only=single_line_only,
        )
        if candidate is None:
            skipped += 1
            continue
        recording_id, audio_url, shabad, line, duration_s, notes, row_text = candidate
        audio_path = manifest_path.parent / "audio" / f"{recording_id}{_audio_suffix(audio_url)}"
        if force or not audio_path.exists():
            download_file(audio_url, audio_path)

        label_path = manifest_path.parent / f"{recording_id}.line_labels.tsv"
        write_line_label_rows(
            [
                {
                    "segment_id": f"{recording_id}_0001",
                    "recording_id": recording_id,
                    "audio_path": os.path.relpath(audio_path, manifest_path.parent),
                    "shabad_id": shabad.shabad_id,
                    "line_id": line.line_id,
                    "line_order": line.order,
                    "start_s": "0",
                    "end_s": format_seconds(duration_s),
                    "state": "line",
                    "word_start_index": "",
                    "word_end_index": "",
                    "phrase_note": "",
                    "segment_type": "vocal",
                    "include_in_eval": "yes",
                    "text": row_text or line.gurmukhi or line.transliteration,
                    "punjabi_translation": _translation_for_line(line, "Punjabi"),
                    "english_translation": _translation_for_line(line, "English"),
                    "notes": notes,
                }
            ],
            label_path,
        )
        register_recording(
            audio_path=audio_path,
            manifest_path=manifest_path,
            recording_id=recording_id,
            shabad_id=shabad.shabad_id,
            kind="kirtan",
            split="review",
            has_vocals=True,
            source=dataset,
            notes=notes,
            line_labels_path=os.path.relpath(label_path, manifest_path.parent),
        )
        recording_ids.append(recording_id)

    return ImportedDatasetSummary(
        dataset=dataset,
        split=split,
        offset=offset,
        requested=limit,
        imported=len(recording_ids),
        skipped=skipped,
        manifest_path=manifest_path,
        recording_ids=recording_ids,
    )


def import_local_parquet_labeled_audio(
    *,
    parquet_path: str | Path,
    dataset: str,
    corpus_path: str | Path,
    recording_manifest_path: str | Path,
    split: str = "train",
    offset: int = 0,
    limit: int = 20,
    min_match_score: float = 0.95,
    single_line_only: bool = True,
    force: bool = False,
) -> ImportedDatasetSummary:
    if limit < 1:
        raise ValueError("limit must be >= 1")

    manifest_path = Path(recording_manifest_path)
    manifest_path.parent.mkdir(parents=True, exist_ok=True)
    lookup = build_corpus_lookup(corpus_path)
    rows = load_parquet_rows(parquet_path, offset=offset, limit=limit)

    recording_ids: list[str] = []
    skipped = 0
    for row in rows:
        candidate = _row_to_import_candidate(
            row,
            dataset=dataset,
            split=split,
            lookup=lookup,
            min_match_score=min_match_score,
            single_line_only=single_line_only,
        )
        if candidate is None:
            skipped += 1
            continue
        recording_id, audio_source, shabad, line, duration_s, notes, row_text = candidate
        audio_path = manifest_path.parent / "audio" / f"{recording_id}{_audio_suffix(audio_source)}"
        if force or not audio_path.exists():
            _write_audio_source(row.get("audio"), audio_source, audio_path)

        label_path = manifest_path.parent / f"{recording_id}.line_labels.tsv"
        write_line_label_rows(
            [
                {
                    "segment_id": f"{recording_id}_0001",
                    "recording_id": recording_id,
                    "audio_path": os.path.relpath(audio_path, manifest_path.parent),
                    "shabad_id": shabad.shabad_id,
                    "line_id": line.line_id,
                    "line_order": line.order,
                    "start_s": "0",
                    "end_s": format_seconds(duration_s),
                    "state": "line",
                    "word_start_index": "",
                    "word_end_index": "",
                    "phrase_note": "",
                    "segment_type": "vocal",
                    "include_in_eval": "yes",
                    "text": row_text or line.gurmukhi or line.transliteration,
                    "punjabi_translation": _translation_for_line(line, "Punjabi"),
                    "english_translation": _translation_for_line(line, "English"),
                    "notes": notes,
                }
            ],
            label_path,
        )
        register_recording(
            audio_path=audio_path,
            manifest_path=manifest_path,
            recording_id=recording_id,
            shabad_id=shabad.shabad_id,
            kind="kirtan",
            split="review",
            has_vocals=True,
            source=dataset,
            notes=notes,
            line_labels_path=os.path.relpath(label_path, manifest_path.parent),
        )
        recording_ids.append(recording_id)

    return ImportedDatasetSummary(
        dataset=dataset,
        split=split,
        offset=offset,
        requested=limit,
        imported=len(recording_ids),
        skipped=skipped,
        manifest_path=manifest_path,
        recording_ids=recording_ids,
    )


def download_dataset_file(
    *,
    dataset: str,
    repo_path: str,
    output_path: str | Path,
    force: bool = False,
) -> Path:
    destination = Path(output_path)
    if destination.exists() and not force:
        return destination
    url = HF_RESOLVE_URL.format(
        dataset=urllib.parse.quote(dataset, safe="/"),
        path=urllib.parse.quote(repo_path, safe="/"),
    )
    download_file(url, destination)
    return destination


def load_parquet_rows(path: str | Path, *, offset: int, limit: int) -> list[dict[str, Any]]:
    try:
        import pyarrow.parquet as pq
    except ImportError as exc:
        raise RuntimeError(
            "Reading local parquet shards requires pyarrow. "
            "Install it with: python3.11 -m pip install pyarrow"
        ) from exc

    parquet_file = pq.ParquetFile(path)
    remaining_skip = max(offset, 0)
    remaining_take = limit
    rows: list[dict[str, Any]] = []
    for batch in parquet_file.iter_batches(batch_size=256):
        batch_size = batch.num_rows
        if remaining_skip >= batch_size:
            remaining_skip -= batch_size
            continue
        table = batch.to_pydict()
        start = remaining_skip
        remaining_skip = 0
        take = min(remaining_take, batch_size - start)
        for row_index in range(start, start + take):
            rows.append({key: values[row_index] for key, values in table.items()})
        remaining_take -= take
        if remaining_take <= 0:
            break
    return rows


def build_corpus_lookup(corpus_path: str | Path) -> CorpusLookup:
    shabads = load_shabads(corpus_path)
    shabads_by_id = {shabad.shabad_id: shabad for shabad in shabads}
    shabads_by_original_id: dict[str, Shabad] = {}
    lines_by_id: dict[str, tuple[Shabad, Line]] = {}
    lines_by_original_id: dict[str, tuple[Shabad, Line]] = {}
    for shabad in shabads:
        original_shabad_id = str(shabad.metadata.get("original_shabad_id", ""))
        if original_shabad_id:
            shabads_by_original_id[original_shabad_id] = shabad
        for line in shabad.lines:
            lines_by_id[line.line_id] = (shabad, line)
            original_line_id = str(line.metadata.get("original_line_id", ""))
            if original_line_id:
                lines_by_original_id[original_line_id] = (shabad, line)
    return CorpusLookup(
        shabads_by_id=shabads_by_id,
        shabads_by_original_id=shabads_by_original_id,
        lines_by_id=lines_by_id,
        lines_by_original_id=lines_by_original_id,
    )


def fetch_dataset_rows(
    *,
    dataset: str,
    config: str,
    split: str,
    offset: int,
    length: int,
) -> dict[str, Any]:
    params = urllib.parse.urlencode(
        {
            "dataset": dataset,
            "config": config,
            "split": split,
            "offset": str(offset),
            "length": str(length),
        }
    )
    request = urllib.request.Request(
        f"{DATASETS_ROWS_URL}?{params}",
        headers=_hf_headers(),
    )
    try:
        with urllib.request.urlopen(request, timeout=60) as response:
            payload = json.loads(response.read().decode("utf-8"))
    except HTTPError as exc:
        if exc.code in {401, 403, 404}:
            raise RuntimeError(
                f"Could not access Hugging Face dataset {dataset!r}. "
                "If it is private or gated, set HF_TOKEN and retry."
            ) from exc
        raise
    if "error" in payload:
        raise RuntimeError(str(payload["error"]))
    return payload


def download_file(url: str, output_path: str | Path) -> None:
    destination = Path(output_path)
    destination.parent.mkdir(parents=True, exist_ok=True)
    request = urllib.request.Request(url, headers=_hf_headers())
    with urllib.request.urlopen(request, timeout=120) as response:
        temporary_path = destination.with_suffix(destination.suffix + ".part")
        with temporary_path.open("wb") as output:
            shutil.copyfileobj(response, output, length=1024 * 1024)
        temporary_path.replace(destination)


def _hf_headers() -> dict[str, str]:
    headers = {"User-Agent": "Khoji/0.1"}
    token = os.environ.get("HF_TOKEN") or os.environ.get("HUGGINGFACE_TOKEN")
    if token:
        headers["Authorization"] = f"Bearer {token}"
    return headers


def _row_to_import_candidate(
    row: dict[str, Any],
    *,
    dataset: str,
    split: str,
    lookup: CorpusLookup,
    min_match_score: float,
    single_line_only: bool,
) -> tuple[str, str, Shabad, Line, float, str, str] | None:
    line_ids = _canonical_line_ids(row)
    if not line_ids:
        return None
    if single_line_only and len(line_ids) != 1:
        return None

    score = _optional_float(row.get("canonical_match_score"))
    if score is not None and score < min_match_score:
        return None

    resolved_lines = [_resolve_line_id(line_id, lookup) for line_id in line_ids]
    resolved_lines = [resolved for resolved in resolved_lines if resolved is not None]
    if not resolved_lines:
        return None
    shabad, line = resolved_lines[0]
    row_shabad = _resolve_shabad_id(str(row.get("canonical_shabad_id") or ""), lookup)
    if row_shabad is not None and row_shabad.shabad_id != shabad.shabad_id:
        return None

    audio_url = _audio_url(row.get("audio"))
    if not audio_url:
        return None
    duration_s = _duration_seconds(row)
    if duration_s <= 0:
        return None

    clip_id = str(row.get("clip_id") or row.get("segment_id") or row.get("id") or "")
    if not clip_id:
        video_id = str(row.get("video_id") or "clip")
        start_s = str(row.get("start_s") or "0")
        clip_id = f"{video_id}_{start_s}"
    recording_id = _slug_recording_id(dataset, clip_id)
    row_text = str(row.get("final_text") or row.get("sggs_line") or row.get("text") or "")
    notes = json.dumps(
        {
            "dataset": dataset,
            "split": split,
            "clip_id": clip_id,
            "video_id": row.get("video_id", ""),
            "source_start_s": row.get("start_s", ""),
            "source_end_s": row.get("end_s", ""),
            "canonical_match_score": row.get("canonical_match_score", ""),
            "decision": row.get("decision", ""),
            "caption_lang": row.get("caption_lang", ""),
            "raw_text": row.get("raw_text", ""),
        },
        ensure_ascii=False,
        separators=(",", ":"),
    )
    return recording_id, audio_url, shabad, line, duration_s, notes, row_text


def _canonical_line_ids(row: dict[str, Any]) -> list[str]:
    for key in ("canonical_line_ids", "line_ids", "sggs_line_ids"):
        raw = row.get(key)
        if isinstance(raw, list):
            return [str(value) for value in raw if str(value)]
        if isinstance(raw, str) and raw.strip():
            try:
                parsed = json.loads(raw)
            except json.JSONDecodeError:
                parsed = [part.strip() for part in re.split(r"[,| ]+", raw) if part.strip()]
            if isinstance(parsed, list):
                return [str(value) for value in parsed if str(value)]
    for key in ("canonical_line_id", "line_id", "sggs_line_id"):
        raw = str(row.get(key) or "")
        if raw:
            return [raw]
    return []


def _resolve_line_id(raw_line_id: str, lookup: CorpusLookup) -> tuple[Shabad, Line] | None:
    line_id = raw_line_id if raw_line_id.startswith("SGGS:") else f"SGGS:{raw_line_id}"
    if line_id in lookup.lines_by_id:
        return lookup.lines_by_id[line_id]
    if raw_line_id in lookup.lines_by_original_id:
        return lookup.lines_by_original_id[raw_line_id]
    return None


def _resolve_shabad_id(raw_shabad_id: str, lookup: CorpusLookup) -> Shabad | None:
    if not raw_shabad_id:
        return None
    shabad_id = raw_shabad_id if raw_shabad_id.startswith("SGGS:") else f"SGGS:{raw_shabad_id}"
    return lookup.shabads_by_id.get(shabad_id) or lookup.shabads_by_original_id.get(raw_shabad_id)


def _audio_url(raw_audio: Any) -> str:
    if isinstance(raw_audio, dict):
        return str(raw_audio.get("src") or raw_audio.get("path") or "embedded-audio.flac")
    if isinstance(raw_audio, list) and raw_audio:
        return _audio_url(raw_audio[0])
    return ""


def _write_audio_source(raw_audio: Any, audio_source: str, output_path: Path) -> None:
    if isinstance(raw_audio, dict):
        audio_bytes = raw_audio.get("bytes")
        if isinstance(audio_bytes, bytes):
            output_path.parent.mkdir(parents=True, exist_ok=True)
            output_path.write_bytes(audio_bytes)
            return
        if isinstance(audio_bytes, bytearray):
            output_path.parent.mkdir(parents=True, exist_ok=True)
            output_path.write_bytes(bytes(audio_bytes))
            return
    if audio_source and audio_source.startswith(("http://", "https://", "file://")):
        download_file(audio_source, output_path)
        return
    raise RuntimeError("Parquet row does not contain embedded audio bytes or a downloadable URL")


def _duration_seconds(row: dict[str, Any]) -> float:
    duration_s = _optional_float(row.get("duration_s"))
    if duration_s is not None:
        return duration_s
    start_s = _optional_float(row.get("start_s"))
    end_s = _optional_float(row.get("end_s"))
    if start_s is not None and end_s is not None and end_s > start_s:
        return end_s - start_s
    return 0


def _optional_float(raw: Any) -> float | None:
    if raw in {None, ""}:
        return None
    try:
        return float(raw)
    except (TypeError, ValueError):
        return None


def _slug_recording_id(dataset: str, clip_id: str) -> str:
    dataset_slug = dataset.split("/")[-1].replace("_", "-")
    slug = re.sub(r"[^a-zA-Z0-9]+", "_", f"{dataset_slug}_{clip_id}").strip("_").lower()
    return slug[:140] or "hf_labeled_clip"


def _audio_suffix(audio_url: str) -> str:
    path = urllib.parse.urlparse(audio_url).path
    suffix = Path(path).suffix.lower()
    if re.fullmatch(r"\.[a-z0-9]{1,8}", suffix):
        return suffix
    return ".flac"


def _translation_for_line(line: Line, language: str) -> str:
    for translation in line.metadata.get("translations", []):
        if translation.get("language") == language:
            return str(translation.get("text", ""))
    if language == "English":
        return line.english
    return ""
