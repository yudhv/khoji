#!/usr/bin/env python3
from __future__ import annotations

import argparse
import csv
import json
import math
import subprocess
from collections import Counter, defaultdict
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any


DEFAULT_SOURCE = "surindersinghssj/gurbani-kirtan-yt-captions-300h-canonical"


@dataclass(frozen=True)
class Example:
    example_id: str
    recording_id: str
    audio_path: str
    shabad_id: str
    line_id: str
    video_id: str
    start_s: float
    end_s: float
    duration_s: float


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Train a tiny audio-feature retrieval baseline over labeled Khoji clips."
    )
    parser.add_argument(
        "--recordings",
        type=Path,
        default=Path("data/phase1/recordings/manifest.jsonl"),
    )
    parser.add_argument("--source", default=DEFAULT_SOURCE)
    parser.add_argument("--targets", nargs="+", default=["shabad", "line"])
    parser.add_argument("--min-examples", type=int, default=2)
    parser.add_argument("--test-fraction", type=float, default=0.25)
    parser.add_argument(
        "--split-file",
        type=Path,
        help="Optional JSON split file created by scripts/create_hf_video_split.py.",
    )
    parser.add_argument("--seed", type=int, default=13)
    parser.add_argument(
        "--cache",
        type=Path,
        default=Path("data/phase1/eval/tiny_audio_features.npz"),
    )
    parser.add_argument("--refresh-cache", action="store_true")
    parser.add_argument(
        "--json-output",
        type=Path,
        default=Path("data/phase1/eval/tiny_audio_retrieval_report.json"),
    )
    parser.add_argument(
        "--md-output",
        type=Path,
        default=Path("data/phase1/eval/tiny_audio_retrieval_report.md"),
    )
    args = parser.parse_args()

    np = _numpy()
    examples = load_examples(args.recordings, source=args.source)
    if not examples:
        raise SystemExit("No labeled examples found")
    split_ids = load_split_ids(args.split_file) if args.split_file else None

    features = feature_matrix(
        examples,
        cache_path=args.cache,
        refresh_cache=args.refresh_cache,
        np=np,
    )

    caveat = (
        "This is a random stratified clip split over imported silver labels. "
        "It is a sanity check, not evidence of cross-video or arbitrary-kirtan generalization."
    )
    if split_ids:
        caveat = (
            "This is a held-out-video split over imported silver labels. "
            "Only test examples whose labels are present in train are scored; "
            "excluded unseen-label counts are reported separately."
        )

    report: dict[str, Any] = {
        "source": args.source,
        "recordings_manifest": str(args.recordings),
        "total_examples": len(examples),
        "dataset_stats": dataset_stats(examples),
        "split_file": str(args.split_file) if args.split_file else "",
        "targets": {},
        "caveat": caveat,
    }
    for target in args.targets:
        report["targets"][target] = train_and_evaluate_target(
            examples,
            features,
            target=target,
            min_examples=args.min_examples,
            test_fraction=args.test_fraction,
            split_ids=split_ids,
            seed=args.seed,
            np=np,
        )

    args.json_output.parent.mkdir(parents=True, exist_ok=True)
    args.json_output.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    args.md_output.parent.mkdir(parents=True, exist_ok=True)
    args.md_output.write_text(render_markdown(report), encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False, indent=2))
    print(f"\nWrote {args.json_output}")
    print(f"Wrote {args.md_output}")


def load_examples(recording_manifest_path: Path, *, source: str) -> list[Example]:
    root = recording_manifest_path.parent
    examples: list[Example] = []
    for raw in recording_manifest_path.read_text(encoding="utf-8").splitlines():
        if not raw.strip():
            continue
        recording = json.loads(raw)
        if source and recording.get("source") != source:
            continue
        label_path = root / (
            recording.get("line_labels_path")
            or f"{recording['recording_id']}.line_labels.tsv"
        )
        if not label_path.exists():
            continue
        audio_path = Path(recording["audio_path"])
        if not audio_path.is_absolute():
            audio_path = root / audio_path
        with label_path.open(encoding="utf-8", newline="") as file:
            for row in csv.DictReader(file, delimiter="\t"):
                if row.get("include_in_eval") != "yes":
                    continue
                if row.get("state", "line") != "line":
                    continue
                line_id = row.get("line_id", "")
                shabad_id = row.get("shabad_id", "")
                if not line_id or not shabad_id:
                    continue
                notes = parse_notes(row.get("notes") or recording.get("notes", ""))
                start_s = parse_float(row.get("start_s"), default=0.0)
                end_s = parse_float(row.get("end_s"), default=recording["duration_ms"] / 1000)
                if end_s <= start_s:
                    continue
                examples.append(
                    Example(
                        example_id=row.get("segment_id") or recording["recording_id"],
                        recording_id=recording["recording_id"],
                        audio_path=str(audio_path),
                        shabad_id=shabad_id,
                        line_id=line_id,
                        video_id=str(notes.get("video_id", "")),
                        start_s=start_s,
                        end_s=end_s,
                        duration_s=max(0.0, end_s - start_s),
                    )
                )
    return examples


def feature_matrix(
    examples: list[Example],
    *,
    cache_path: Path,
    refresh_cache: bool,
    np,
):
    if cache_path.exists() and not refresh_cache:
        cached = np.load(cache_path, allow_pickle=True)
        cached_ids = [str(value) for value in cached["example_ids"]]
        if cached_ids == [feature_cache_key(example) for example in examples]:
            return cached["features"]

    rows = []
    for index, example in enumerate(examples, 1):
        print(f"Extracting features {index}/{len(examples)}: {example.recording_id}")
        rows.append(
            extract_audio_features(
                Path(example.audio_path),
                start_s=example.start_s,
                end_s=example.end_s,
                np=np,
            )
        )
    features = np.vstack(rows)
    cache_path.parent.mkdir(parents=True, exist_ok=True)
    np.savez_compressed(
        cache_path,
        example_ids=np.array([feature_cache_key(example) for example in examples], dtype=object),
        features=features,
    )
    return features


def extract_audio_features(audio_path: Path, *, start_s: float, end_s: float, np):
    samples, sample_rate = decode_audio(audio_path, start_s=start_s, end_s=end_s, np=np)
    if samples.size == 0:
        raise RuntimeError(f"No decoded samples: {audio_path}")
    frame_length = 400
    hop_length = 160
    n_fft = 512
    if samples.size < frame_length:
        samples = np.pad(samples, (0, frame_length - samples.size))
    frame_count = 1 + max(0, (samples.size - frame_length) // hop_length)
    offsets = hop_length * np.arange(frame_count)[:, None] + np.arange(frame_length)[None, :]
    frames = samples[offsets] * np.hanning(frame_length)
    spectrum = np.fft.rfft(frames, n=n_fft)
    power = (np.abs(spectrum) ** 2) / n_fft
    mel_filterbank = build_mel_filterbank(sample_rate, n_fft, 40, np=np)
    log_mel = np.log(power @ mel_filterbank.T + 1e-8)
    rms = np.sqrt(np.mean(frames**2, axis=1) + 1e-12)
    zcr = np.mean(np.abs(np.diff(np.signbit(frames), axis=1)), axis=1)
    duration = samples.size / sample_rate
    return np.concatenate(
        [
            log_mel.mean(axis=0),
            log_mel.std(axis=0),
            np.percentile(log_mel, 10, axis=0),
            np.percentile(log_mel, 90, axis=0),
            np.array(
                [
                    rms.mean(),
                    rms.std(),
                    np.percentile(rms, 90),
                    zcr.mean(),
                    zcr.std(),
                    np.percentile(zcr, 90),
                    duration,
                ],
                dtype=np.float64,
            ),
        ]
    )


def decode_audio(audio_path: Path, *, start_s: float, end_s: float, np) -> tuple[Any, int]:
    sample_rate = 16_000
    duration_s = max(0.001, end_s - start_s)
    result = subprocess.run(
        [
            "ffmpeg",
            "-hide_banner",
            "-loglevel",
            "error",
            "-ss",
            f"{max(0.0, start_s):.3f}",
            "-i",
            str(audio_path),
            "-t",
            f"{duration_s:.3f}",
            "-ac",
            "1",
            "-ar",
            str(sample_rate),
            "-f",
            "f32le",
            "pipe:1",
        ],
        check=True,
        capture_output=True,
    )
    return np.frombuffer(result.stdout, dtype=np.float32), sample_rate


def feature_cache_key(example: Example) -> str:
    return (
        f"{example.example_id}|{example.audio_path}|"
        f"{example.start_s:.3f}|{example.end_s:.3f}|"
        f"{example.shabad_id}|{example.line_id}"
    )


def build_mel_filterbank(sample_rate: int, n_fft: int, n_mels: int, *, np):
    def hz_to_mel(hz: float) -> float:
        return 2595.0 * math.log10(1.0 + hz / 700.0)

    def mel_to_hz(mel: float) -> float:
        return 700.0 * (10 ** (mel / 2595.0) - 1.0)

    mel_points = np.linspace(hz_to_mel(40), hz_to_mel(sample_rate / 2), n_mels + 2)
    hz_points = np.array([mel_to_hz(mel) for mel in mel_points])
    bins = np.floor((n_fft + 1) * hz_points / sample_rate).astype(int)
    filterbank = np.zeros((n_mels, n_fft // 2 + 1), dtype=np.float64)
    for mel_index in range(1, n_mels + 1):
        left, center, right = bins[mel_index - 1 : mel_index + 2]
        if center == left:
            center += 1
        if right == center:
            right += 1
        for bin_index in range(left, center):
            if 0 <= bin_index < filterbank.shape[1]:
                filterbank[mel_index - 1, bin_index] = (bin_index - left) / (center - left)
        for bin_index in range(center, right):
            if 0 <= bin_index < filterbank.shape[1]:
                filterbank[mel_index - 1, bin_index] = (right - bin_index) / (right - center)
    return filterbank


def train_and_evaluate_target(
    examples: list[Example],
    features,
    *,
    target: str,
    min_examples: int,
    test_fraction: float,
    split_ids: dict[str, set[str]] | None,
    seed: int,
    np,
) -> dict[str, Any]:
    labels = [label_for(example, target) for example in examples]
    counts = Counter(labels)
    if split_ids:
        return train_and_evaluate_fixed_split(
            examples,
            features,
            labels,
            counts,
            target=target,
            min_examples=min_examples,
            split_ids=split_ids,
            np=np,
        )
    eligible_indices = [
        index for index, label in enumerate(labels) if counts[label] >= min_examples
    ]
    if len(eligible_indices) < 2:
        return {"error": "Not enough repeated classes to evaluate"}
    y = [labels[index] for index in eligible_indices]
    x = features[eligible_indices]
    train_indices, test_indices = stratified_split(y, test_fraction=test_fraction, seed=seed)
    train_x = x[train_indices]
    test_x = x[test_indices]
    train_y = [y[index] for index in train_indices]
    test_y = [y[index] for index in test_indices]

    mean = train_x.mean(axis=0)
    std = train_x.std(axis=0) + 1e-6
    train_x = (train_x - mean) / std
    test_x = (test_x - mean) / std
    classes, centroids = fit_centroid_model(train_x, train_y, np=np)
    metrics = evaluate_centroids(test_x, test_y, classes, centroids, np=np)
    majority = Counter(train_y).most_common(1)[0][1] / len(train_y)
    return {
        "target": target,
        "total_classes": len(counts),
        "eligible_classes": len({label for label in y}),
        "eligible_examples": len(y),
        "train_examples": len(train_indices),
        "test_examples": len(test_indices),
        "feature_dim": int(features.shape[1]),
        "classifier": "nearest_centroid_logmel_summary",
        "split": "random_stratified_clip_split",
        "min_examples_per_class": min_examples,
        "majority_train_fraction": majority,
        **metrics,
    }


def train_and_evaluate_fixed_split(
    examples: list[Example],
    features,
    labels: list[str],
    counts: Counter[str],
    *,
    target: str,
    min_examples: int,
    split_ids: dict[str, set[str]],
    np,
) -> dict[str, Any]:
    train_candidate_indices = [
        index
        for index, example in enumerate(examples)
        if example.recording_id in split_ids["train"]
    ]
    test_candidate_indices = [
        index
        for index, example in enumerate(examples)
        if example.recording_id in split_ids["test"]
    ]
    train_counts = Counter(labels[index] for index in train_candidate_indices)
    eligible_train_labels = {
        label for label, count in train_counts.items() if count >= min_examples
    }
    train_indices = [
        index for index in train_candidate_indices if labels[index] in eligible_train_labels
    ]
    test_indices = [
        index for index in test_candidate_indices if labels[index] in eligible_train_labels
    ]
    if not train_indices or not test_indices:
        return {
            "target": target,
            "total_classes": len(counts),
            "split": "held_out_video",
            "error": "Not enough overlapping train/test labels to evaluate",
            "raw_train_examples": len(train_candidate_indices),
            "raw_test_examples": len(test_candidate_indices),
            "eligible_train_classes": len(eligible_train_labels),
        }

    train_x = features[train_indices]
    test_x = features[test_indices]
    train_y = [labels[index] for index in train_indices]
    test_y = [labels[index] for index in test_indices]
    mean = train_x.mean(axis=0)
    std = train_x.std(axis=0) + 1e-6
    train_x = (train_x - mean) / std
    test_x = (test_x - mean) / std
    classes, centroids = fit_centroid_model(train_x, train_y, np=np)
    metrics = evaluate_centroids(test_x, test_y, classes, centroids, np=np)
    majority = Counter(train_y).most_common(1)[0][1] / len(train_y)
    return {
        "target": target,
        "total_classes": len(counts),
        "eligible_classes": len(set(train_y)),
        "eligible_examples": len(train_indices) + len(test_indices),
        "train_examples": len(train_indices),
        "test_examples": len(test_indices),
        "raw_train_examples": len(train_candidate_indices),
        "raw_test_examples": len(test_candidate_indices),
        "excluded_unseen_test_examples": len(test_candidate_indices) - len(test_indices),
        "feature_dim": int(features.shape[1]),
        "classifier": "nearest_centroid_logmel_summary",
        "split": "held_out_video",
        "min_examples_per_class": min_examples,
        "majority_train_fraction": majority,
        **metrics,
    }


def fit_centroid_model(x, y: list[str], *, np):
    classes = sorted(set(y))
    centroids = []
    for class_id in classes:
        class_rows = x[[index for index, label in enumerate(y) if label == class_id]]
        centroid = class_rows.mean(axis=0)
        norm = np.linalg.norm(centroid) + 1e-12
        centroids.append(centroid / norm)
    return classes, np.vstack(centroids)


def evaluate_centroids(x, y: list[str], classes: list[str], centroids, *, np) -> dict[str, Any]:
    normalized = x / (np.linalg.norm(x, axis=1, keepdims=True) + 1e-12)
    scores = normalized @ centroids.T
    order = np.argsort(-scores, axis=1)
    metrics: dict[str, Any] = {}
    for k in (1, 3, 5):
        hits = 0
        for row_index, true_label in enumerate(y):
            top = [classes[class_index] for class_index in order[row_index, : min(k, len(classes))]]
            hits += int(true_label in top)
        metrics[f"top_{k}_accuracy"] = hits / len(y)
    return metrics


def stratified_split(
    labels: list[str],
    *,
    test_fraction: float,
    seed: int,
) -> tuple[list[int], list[int]]:
    import random

    rng = random.Random(seed)
    groups: dict[str, list[int]] = defaultdict(list)
    for index, label in enumerate(labels):
        groups[label].append(index)
    train_indices: list[int] = []
    test_indices: list[int] = []
    for indices in groups.values():
        shuffled = list(indices)
        rng.shuffle(shuffled)
        test_count = max(1, round(len(shuffled) * test_fraction))
        test_count = min(test_count, len(shuffled) - 1)
        test_indices.extend(shuffled[:test_count])
        train_indices.extend(shuffled[test_count:])
    rng.shuffle(train_indices)
    rng.shuffle(test_indices)
    return train_indices, test_indices


def dataset_stats(examples: list[Example]) -> dict[str, Any]:
    line_counts = Counter(example.line_id for example in examples)
    shabad_counts = Counter(example.shabad_id for example in examples)
    video_counts = Counter(example.video_id for example in examples)
    line_video_sets: dict[str, set[str]] = defaultdict(set)
    shabad_video_sets: dict[str, set[str]] = defaultdict(set)
    for example in examples:
        line_video_sets[example.line_id].add(example.video_id)
        shabad_video_sets[example.shabad_id].add(example.video_id)
    return {
        "unique_lines": len(line_counts),
        "unique_shabads": len(shabad_counts),
        "unique_videos": len(video_counts),
        "line_classes_with_2plus_examples": sum(1 for count in line_counts.values() if count >= 2),
        "shabad_classes_with_2plus_examples": sum(
            1 for count in shabad_counts.values() if count >= 2
        ),
        "line_classes_seen_in_2plus_videos": sum(
            1 for videos in line_video_sets.values() if len(videos) >= 2
        ),
        "shabad_classes_seen_in_2plus_videos": sum(
            1 for videos in shabad_video_sets.values() if len(videos) >= 2
        ),
        "top_lines": line_counts.most_common(10),
        "top_shabads": shabad_counts.most_common(10),
        "videos": video_counts.most_common(),
    }


def render_markdown(report: dict[str, Any]) -> str:
    lines = [
        "# Tiny Audio Retrieval Baseline",
        "",
        f"Source: `{report['source']}`",
        f"Total examples: `{report['total_examples']}`",
    ]
    if report.get("split_file"):
        lines.append(f"Split file: `{report['split_file']}`")
    lines.extend(
        [
            "",
            "This is a sanity-check model over imported silver labels. It uses only audio features "
            "and canonical IDs; it does not use transliteration, English, or generated text.",
            "",
            "## Dataset",
            "",
        ]
    )
    for key, value in report["dataset_stats"].items():
        if key.startswith("top_") or key == "videos":
            continue
        lines.append(f"- `{key}`: `{value}`")
    lines.extend(["", "## Results", ""])
    for target, result in report["targets"].items():
        lines.append(f"### {target}")
        lines.append("")
        if result.get("error"):
            lines.append(result["error"])
            lines.append("")
            continue
        for key in (
            "eligible_classes",
            "eligible_examples",
            "train_examples",
            "test_examples",
            "raw_train_examples",
            "raw_test_examples",
            "excluded_unseen_test_examples",
            "top_1_accuracy",
            "top_3_accuracy",
            "top_5_accuracy",
        ):
            if key not in result:
                continue
            value = result[key]
            if isinstance(value, float):
                value = f"{value:.3f}"
            lines.append(f"- `{key}`: `{value}`")
        lines.append("")
    lines.extend(
        [
            "## Caveat",
            "",
            report["caveat"],
            "",
            "Use this result to decide whether the training/evaluation plumbing works. "
            "For held-out-video reports, the scored subset can be much smaller than the "
            "raw test set because labels unseen in train cannot be classified by this "
            "nearest-centroid baseline.",
            "",
        ]
    )
    return "\n".join(lines)


def label_for(example: Example, target: str) -> str:
    if target == "line":
        return example.line_id
    if target == "shabad":
        return example.shabad_id
    raise ValueError(f"Unknown target: {target}")


def parse_float(value: Any, *, default: float) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def parse_notes(value: str) -> dict[str, Any]:
    if not value:
        return {}
    try:
        parsed = json.loads(value)
    except json.JSONDecodeError:
        return {}
    return parsed if isinstance(parsed, dict) else {}


def load_split_ids(path: Path) -> dict[str, set[str]]:
    payload = json.loads(path.read_text(encoding="utf-8"))
    splits = payload.get("splits", {})
    train = splits.get("train", [])
    test = splits.get("test", [])
    if not isinstance(train, list) or not isinstance(test, list):
        raise SystemExit(f"Invalid split file: {path}")
    return {
        "train": {str(item) for item in train},
        "test": {str(item) for item in test},
    }


def _numpy():
    try:
        import numpy as np
    except ImportError as exc:
        raise SystemExit(
            "This script needs numpy. Run with: "
            "PYTHONPATH=src uv run --python 3.11 --with numpy python "
            "scripts/train_tiny_audio_retrieval.py"
        ) from exc
    return np


if __name__ == "__main__":
    main()
