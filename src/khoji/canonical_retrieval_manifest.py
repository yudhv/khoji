from __future__ import annotations

import json
from collections import Counter
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Mapping

from .line_labels import load_line_label_rows
from .recordings import RecordingLabel, load_recording_manifest


class CanonicalRetrievalManifestError(ValueError):
    pass


@dataclass(frozen=True)
class RetrievalEvaluationExample:
    example_id: str
    recording_id: str
    audio_path: str
    start_s: float
    end_s: float
    duration_s: float
    shabad_id: str
    line_id: str
    video_id: str
    split: str
    source: str
    label_path: str
    notes: dict[str, Any]

    @property
    def gold_shabad_id(self) -> str:
        return self.shabad_id

    @property
    def gold_line_id(self) -> str:
        return self.line_id

    def to_dict(self) -> dict[str, Any]:
        data = asdict(self)
        data["gold_shabad_id"] = self.shabad_id
        data["gold_line_id"] = self.line_id
        return data


@dataclass(frozen=True)
class RetrievalEvaluationManifest:
    examples: list[RetrievalEvaluationExample]
    coverage_counts: dict[str, int]

    def to_dict(self) -> dict[str, Any]:
        return {
            "examples": [example.to_dict() for example in self.examples],
            "coverage_counts": dict(self.coverage_counts),
        }


@dataclass(frozen=True)
class CanonicalRetrievalExample:
    example_id: str
    recording_id: str
    audio_path: str
    start_s: float
    end_s: float
    video_id: str
    gold_shabad_id: str
    gold_line_id: str
    split: str
    source: str

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class CanonicalRetrievalCoverage:
    recordings_total: int
    recordings_considered: int
    recordings_skipped_source: int
    label_rows_total: int
    examples_included: int
    skipped_missing_label_files: int
    skipped_incomplete_labels: int
    skipped_non_line_labels: int
    skipped_non_eval_labels: int

    def to_dict(self) -> dict[str, int]:
        return asdict(self)


@dataclass(frozen=True)
class CanonicalRetrievalManifest:
    examples: tuple[CanonicalRetrievalExample, ...]
    coverage: CanonicalRetrievalCoverage

    def to_dict(self) -> dict[str, Any]:
        return {
            "examples": [example.to_dict() for example in self.examples],
            "coverage": self.coverage.to_dict(),
        }


def build_retrieval_evaluation_manifest(
    recording_manifest_path: str | Path,
    *,
    source: str = "",
    require_video_id: bool = True,
) -> RetrievalEvaluationManifest:
    examples, counts = _build_retrieval_examples(
        recording_manifest_path,
        source=source,
        require_video_id=require_video_id,
        qualify_example_id=False,
        skip_recording_without_video=require_video_id,
    )
    return RetrievalEvaluationManifest(
        examples=examples,
        coverage_counts=_legacy_coverage_counts(counts),
    )


def build_canonical_retrieval_manifest(
    recording_manifest_path: str | Path,
    *,
    source: str = "",
    split_path: str | Path | None = None,
    split_by_recording_id: Mapping[str, str] | None = None,
) -> CanonicalRetrievalManifest:
    split_membership: dict[str, str] = {}
    if split_path is not None:
        split_membership.update(load_split_membership(split_path))
    if split_by_recording_id is not None:
        split_membership.update(
            {str(recording_id): str(split) for recording_id, split in split_by_recording_id.items()}
        )

    examples, counts = _build_retrieval_examples(
        recording_manifest_path,
        source=source,
        split_by_recording_id=split_membership,
    )
    canonical_examples = tuple(
        CanonicalRetrievalExample(
            example_id=example.example_id,
            recording_id=example.recording_id,
            audio_path=example.audio_path,
            start_s=example.start_s,
            end_s=example.end_s,
            video_id=example.video_id,
            gold_shabad_id=example.shabad_id,
            gold_line_id=example.line_id,
            split=example.split,
            source=example.source,
        )
        for example in examples
    )
    return CanonicalRetrievalManifest(
        examples=canonical_examples,
        coverage=_canonical_coverage(counts),
    )


def write_canonical_retrieval_manifest(
    manifest: CanonicalRetrievalManifest,
    path: str | Path,
) -> None:
    output_path = Path(path)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(
        json.dumps(manifest.to_dict(), ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )


def load_split_ids(path: str | Path) -> dict[str, set[str]]:
    split_path = Path(path)
    payload = json.loads(split_path.read_text(encoding="utf-8"))
    splits = payload.get("splits", {}) if isinstance(payload, dict) else {}
    train = splits.get("train", [])
    test = splits.get("test", [])
    if not isinstance(train, list) or not isinstance(test, list):
        raise CanonicalRetrievalManifestError(f"Invalid split file: {split_path}")
    return {
        "train": {str(item) for item in train},
        "test": {str(item) for item in test},
    }


def load_split_membership(path: str | Path) -> dict[str, str]:
    split_path = Path(path)
    payload = json.loads(split_path.read_text(encoding="utf-8"))
    splits = payload.get("splits") if isinstance(payload, dict) else None
    if not isinstance(splits, dict):
        raise CanonicalRetrievalManifestError(f"Invalid split file: {split_path}")

    membership: dict[str, str] = {}
    for split_name, recording_ids in splits.items():
        if not isinstance(recording_ids, list):
            raise CanonicalRetrievalManifestError(
                f"Invalid recording list for split {split_name}: {split_path}"
            )
        for recording_id in recording_ids:
            key = str(recording_id)
            if key in membership:
                raise CanonicalRetrievalManifestError(
                    f"Recording {key} appears in multiple splits"
                )
            membership[key] = str(split_name)
    return membership


def parse_notes(value: Any) -> dict[str, Any]:
    text = str(value or "").strip()
    if not text:
        return {}
    try:
        parsed = json.loads(text)
    except json.JSONDecodeError:
        return {}
    return parsed if isinstance(parsed, dict) else {}


def optional_float(value: Any) -> float | None:
    text = str(value if value is not None else "").strip()
    if not text:
        return None
    try:
        return float(text)
    except ValueError:
        return None


def _build_retrieval_examples(
    recording_manifest_path: str | Path,
    *,
    source: str = "",
    require_video_id: bool = True,
    split_by_recording_id: Mapping[str, str] | None = None,
    qualify_example_id: bool = True,
    skip_recording_without_video: bool = False,
) -> tuple[list[RetrievalEvaluationExample], Counter[str]]:
    manifest_path = Path(recording_manifest_path)
    root = manifest_path.parent
    counters: Counter[str] = Counter()
    examples: list[RetrievalEvaluationExample] = []

    recordings = load_recording_manifest(manifest_path)
    counters["recordings_total"] = len(recordings)
    for recording in recordings:
        if source and recording.source != source:
            counters["recordings_skipped_source"] += 1
            continue
        counters["recordings_considered"] += 1

        recording_notes = parse_notes(recording.notes)
        if (
            skip_recording_without_video
            and require_video_id
            and not first_non_empty(recording_notes.get("video_id"))
        ):
            counters["recordings_skipped_missing_video_id"] += 1
            continue

        label_path = _recording_label_path(root, recording)
        if not label_path.exists():
            counters["skipped_missing_label_files"] += 1
            counters["recordings_skipped_missing_label_file"] += 1
            continue

        rows = load_line_label_rows(label_path)
        counters["label_rows_total"] += len(rows)
        audio_path = _recording_audio_path(root, recording)
        split = (
            split_by_recording_id.get(recording.recording_id, recording.split)
            if split_by_recording_id is not None
            else recording.split
        )

        for row_index, row in enumerate(rows, 1):
            reason = _label_exclusion_reason(row)
            if reason == "non_eval":
                counters["skipped_non_eval_labels"] += 1
                counters["labels_skipped_include_in_eval_false"] += 1
                continue
            if reason == "non_line":
                counters["skipped_non_line_labels"] += 1
                state = str(row.get("state", "line")).strip().casefold() or "blank"
                counters[f"labels_skipped_state_{state}"] += 1
                continue

            example = _example_from_label_row(
                row,
                recording=recording,
                recording_notes=recording_notes,
                audio_path=str(audio_path),
                label_path=str(label_path),
                split=split,
                row_index=row_index,
                require_video_id=require_video_id,
                qualify_example_id=qualify_example_id,
                counters=counters,
            )
            if example is None:
                counters["skipped_incomplete_labels"] += 1
                continue

            examples.append(example)
            counters["examples_included"] += 1

    return examples, counters


def _example_from_label_row(
    row: Mapping[str, Any],
    *,
    recording: RecordingLabel,
    recording_notes: Mapping[str, Any],
    audio_path: str,
    label_path: str,
    split: str,
    row_index: int,
    require_video_id: bool,
    qualify_example_id: bool,
    counters: Counter[str],
) -> RetrievalEvaluationExample | None:
    row_notes = parse_notes(row.get("notes", ""))
    combined_notes = {**recording_notes, **row_notes}
    start_s = optional_float(row.get("start_s"))
    end_s = optional_float(row.get("end_s"))
    line_id = first_non_empty(row.get("line_id"))
    shabad_id = first_non_empty(row.get("shabad_id"))
    video_id = first_non_empty(row_notes.get("video_id"), recording_notes.get("video_id"))

    if start_s is None:
        counters["labels_skipped_missing_start_s"] += 1
        return None
    if end_s is None:
        counters["labels_skipped_missing_end_s"] += 1
        return None
    if end_s <= start_s:
        counters["labels_skipped_invalid_time_range"] += 1
        return None
    if not line_id:
        counters["labels_skipped_missing_line_id"] += 1
        return None
    if not shabad_id:
        counters["labels_skipped_missing_shabad_id"] += 1
        return None
    if require_video_id and not video_id:
        counters["labels_skipped_missing_video_id"] += 1
        return None

    return RetrievalEvaluationExample(
        example_id=stable_example_id(
            recording.recording_id,
            row,
            row_index=row_index,
            qualify=qualify_example_id,
        ),
        recording_id=recording.recording_id,
        audio_path=audio_path,
        start_s=start_s,
        end_s=end_s,
        duration_s=end_s - start_s,
        shabad_id=shabad_id,
        line_id=line_id,
        video_id=video_id,
        split=split,
        source=recording.source,
        label_path=label_path,
        notes=combined_notes,
    )


def _canonical_coverage(counts: Counter[str]) -> CanonicalRetrievalCoverage:
    return CanonicalRetrievalCoverage(
        recordings_total=counts["recordings_total"],
        recordings_considered=counts["recordings_considered"],
        recordings_skipped_source=counts["recordings_skipped_source"],
        label_rows_total=counts["label_rows_total"],
        examples_included=counts["examples_included"],
        skipped_missing_label_files=counts["skipped_missing_label_files"],
        skipped_incomplete_labels=counts["skipped_incomplete_labels"],
        skipped_non_line_labels=counts["skipped_non_line_labels"],
        skipped_non_eval_labels=counts["skipped_non_eval_labels"],
    )


def _legacy_coverage_counts(counts: Counter[str]) -> dict[str, int]:
    aggregate_keys = {
        "skipped_incomplete_labels",
        "skipped_missing_label_files",
        "skipped_non_eval_labels",
        "skipped_non_line_labels",
    }
    return {
        key: value
        for key, value in sorted(counts.items())
        if value and key not in aggregate_keys
    }


def _recording_audio_path(root: Path, recording: RecordingLabel) -> Path:
    audio_path = Path(recording.audio_path)
    if audio_path.is_absolute():
        return audio_path
    return root / audio_path


def _recording_label_path(root: Path, recording: RecordingLabel) -> Path:
    raw_path = recording.line_labels_path or f"{recording.recording_id}.line_labels.tsv"
    label_path = Path(raw_path)
    if label_path.is_absolute():
        return label_path
    return (root / label_path).resolve()


def stable_example_id(
    recording_id: str,
    row: Mapping[str, Any],
    *,
    row_index: int,
    qualify: bool = True,
) -> str:
    segment_id = str(row.get("segment_id", "")).strip()
    if segment_id:
        return f"{recording_id}:{segment_id}" if qualify else segment_id
    fallback = f"row-{row_index:04d}"
    return f"{recording_id}:{fallback}" if qualify else fallback


def first_non_empty(*values: Any) -> str:
    for value in values:
        text = str(value if value is not None else "").strip()
        if text:
            return text
    return ""


def _label_exclusion_reason(row: Mapping[str, Any]) -> str:
    include = str(row.get("include_in_eval", "yes")).strip().casefold()
    if include not in {"yes", "true", "1", "y"}:
        return "non_eval"
    state = str(row.get("state", "line")).strip().casefold()
    if state != "line":
        return "non_line"
    return ""
