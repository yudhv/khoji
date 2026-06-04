#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
from collections import Counter
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from khoji.audio_features import LogMelSummaryFeatureExtractor, feature_matrix
from khoji.canonical_retrieval_manifest import (
    RetrievalEvaluationExample,
    build_retrieval_evaluation_manifest,
    load_split_ids,
)
from khoji.canonical_retrieval_reports import (
    build_canonical_retrieval_report,
    render_canonical_retrieval_markdown,
)
from khoji.canonical_retrieval_targets import (
    CanonicalLineTarget,
    build_canonical_retrieval_target_table,
)
from khoji.gurmukhi_units import (
    DEFAULT_GURMUKHI_UNITS_PATH,
    load_gurmukhi_unit_records,
)


DEFAULT_SOURCE = "surindersinghssj/gurbani-kirtan-yt-captions-300h-canonical"


@dataclass(frozen=True)
class EvaluationSplit:
    train: list[RetrievalEvaluationExample]
    test: list[RetrievalEvaluationExample]


def main() -> None:
    parser = argparse.ArgumentParser(
        description=(
            "Evaluate imported labeled audio spans against the full canonical SGGS "
            "Gurmukhi line index."
        )
    )
    parser.add_argument(
        "--units",
        type=Path,
        default=DEFAULT_GURMUKHI_UNITS_PATH,
        help="Compiled canonical Gurmukhi unit JSONL.",
    )
    parser.add_argument(
        "--recordings",
        type=Path,
        default=Path("data/phase1/recordings/manifest.jsonl"),
    )
    parser.add_argument("--source", default=DEFAULT_SOURCE)
    parser.add_argument(
        "--split-file",
        type=Path,
        default=Path("data/phase1/splits/hf_canonical_video_split.json"),
    )
    parser.add_argument(
        "--feature-cache",
        type=Path,
        default=Path("data/phase1/eval/full_corpus_audio_features.npz"),
    )
    parser.add_argument("--refresh-cache", action="store_true")
    parser.add_argument("--ridge", type=float, default=1e-3)
    parser.add_argument(
        "--json-output",
        type=Path,
        default=Path("data/phase1/eval/full_corpus_canonical_retrieval_report.json"),
    )
    parser.add_argument(
        "--md-output",
        type=Path,
        default=Path("data/phase1/eval/full_corpus_canonical_retrieval_report.md"),
    )
    args = parser.parse_args()

    report = evaluate_full_corpus_retrieval(
        units_path=args.units,
        recording_manifest_path=args.recordings,
        source=args.source,
        split_path=args.split_file,
        feature_cache_path=args.feature_cache,
        refresh_cache=args.refresh_cache,
        ridge=args.ridge,
    )

    args.json_output.parent.mkdir(parents=True, exist_ok=True)
    args.json_output.write_text(
        json.dumps(report, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    args.md_output.parent.mkdir(parents=True, exist_ok=True)
    args.md_output.write_text(
        render_full_corpus_markdown(report),
        encoding="utf-8",
    )
    print(json.dumps(report["summary"], ensure_ascii=False, indent=2))
    print(f"\nWrote {args.json_output}")
    print(f"Wrote {args.md_output}")


def evaluate_full_corpus_retrieval(
    *,
    units_path: Path,
    recording_manifest_path: Path,
    source: str,
    split_path: Path,
    feature_cache_path: Path,
    refresh_cache: bool,
    ridge: float,
) -> dict[str, Any]:
    np = _numpy()
    records = load_gurmukhi_unit_records(units_path)
    target_table = build_canonical_retrieval_target_table(records)
    targets = list(target_table.line_targets)
    manifest = build_retrieval_evaluation_manifest(
        recording_manifest_path,
        source=source,
    )
    if not manifest.examples:
        raise SystemExit("No retrieval evaluation examples found")
    split_ids = load_split_ids(split_path)
    split = split_examples(manifest.examples, split_ids)
    if not split.train or not split.test:
        raise SystemExit(f"Split did not produce train/test examples: {split_path}")

    extractor = LogMelSummaryFeatureExtractor()
    audio_features = feature_matrix(
        manifest.examples,
        extractor=extractor,
        cache_path=feature_cache_path,
        refresh_cache=refresh_cache,
        np=np,
    )
    feature_by_example_id = {
        example.example_id: audio_features[index]
        for index, example in enumerate(manifest.examples)
    }

    target_features = build_target_feature_matrix(targets, np=np)
    target_feature_by_line_id = {
        target.line_id: target_features[index]
        for index, target in enumerate(targets)
    }
    train_examples = [
        example
        for example in split.train
        if example.line_id in target_feature_by_line_id
        and example.example_id in feature_by_example_id
    ]
    test_examples = [
        example
        for example in split.test
        if example.line_id in target_feature_by_line_id
        and example.example_id in feature_by_example_id
    ]
    if not train_examples or not test_examples:
        raise SystemExit("No train/test examples remained after target coverage filtering")

    projection = fit_audio_to_target_projection(
        [feature_by_example_id[example.example_id] for example in train_examples],
        [target_feature_by_line_id[example.line_id] for example in train_examples],
        ridge=ridge,
        np=np,
    )
    train_line_ids = {example.line_id for example in train_examples}
    predictions = score_examples(
        test_examples,
        targets,
        target_features,
        projection=projection,
        feature_by_example_id=feature_by_example_id,
        np=np,
    )
    predictions = attach_seen_line_flags(predictions, train_line_ids=train_line_ids)
    retrieval_report = build_canonical_retrieval_report(
        predictions,
        top_ks=(1, 3, 5),
        false_confidence_threshold=0.8,
    )
    return {
        "summary": {
            "source": source,
            "units": str(units_path),
            "recordings_manifest": str(recording_manifest_path),
            "split_file": str(split_path),
            "feature_cache": str(feature_cache_path),
            "model": "ridge_projected_logmel_to_canonical_unit_bow",
            "ridge": ridge,
            "total_examples": len(manifest.examples),
            "canonical_targets": len(targets),
            "train_examples": len(train_examples),
            "test_examples": len(test_examples),
            "train_unique_lines": len(train_line_ids),
            "test_unique_lines": len({example.line_id for example in test_examples}),
            "test_lines_seen_in_train": sum(
                1 for example in test_examples if example.line_id in train_line_ids
            ),
            "test_lines_unseen_in_train": sum(
                1 for example in test_examples if example.line_id not in train_line_ids
            ),
        },
        "manifest": {
            "coverage_counts": {
                **manifest.coverage_counts,
                "canonical_targets": len(targets),
                "train_examples": len(train_examples),
                "test_examples": len(test_examples),
                "target_coverage_excluded_examples": (
                    len(split.train)
                    + len(split.test)
                    - len(train_examples)
                    - len(test_examples)
                ),
            },
        },
        "targets": target_stats(targets),
        "results": retrieval_report,
        "notes": [
            "Text-side retrieval uses canonical Gurmukhi unit IDs only.",
            "This is a first harness baseline, not a final audio model.",
            "Seen-line and unseen-line reports are separated so class overlap does not hide zero-shot behavior.",
        ],
    }


def split_examples(
    examples: list[RetrievalEvaluationExample],
    split_ids: dict[str, set[str]],
) -> EvaluationSplit:
    train = [example for example in examples if example.recording_id in split_ids["train"]]
    test = [example for example in examples if example.recording_id in split_ids["test"]]
    return EvaluationSplit(train=train, test=test)


def build_target_feature_matrix(
    targets: list[CanonicalLineTarget],
    *,
    np,
):
    vocabulary = sorted({unit_id for target in targets for unit_id in target.unit_ids})
    index_by_unit_id = {unit_id: index for index, unit_id in enumerate(vocabulary)}
    matrix = np.zeros((len(targets), len(vocabulary)), dtype=np.float64)
    for row_index, target in enumerate(targets):
        counts = Counter(target.unit_ids)
        for unit_id, count in counts.items():
            matrix[row_index, index_by_unit_id[unit_id]] = count
    return normalize_rows(matrix, np=np)


def fit_audio_to_target_projection(
    audio_rows: list[Any],
    target_rows: list[Any],
    *,
    ridge: float,
    np,
):
    x = np.vstack(audio_rows).astype(np.float64)
    y = np.vstack(target_rows).astype(np.float64)
    x_mean = x.mean(axis=0, keepdims=True)
    x_std = x.std(axis=0, keepdims=True) + 1e-6
    x_norm = (x - x_mean) / x_std
    x_aug = np.hstack([x_norm, np.ones((x_norm.shape[0], 1), dtype=np.float64)])
    lhs = x_aug.T @ x_aug
    lhs += np.eye(lhs.shape[0], dtype=np.float64) * ridge
    rhs = x_aug.T @ y
    weights = np.linalg.solve(lhs, rhs)
    return {
        "x_mean": x_mean,
        "x_std": x_std,
        "weights": weights,
    }


def score_examples(
    examples: list[RetrievalEvaluationExample],
    targets: list[CanonicalLineTarget],
    target_features,
    *,
    projection: dict[str, Any],
    feature_by_example_id: dict[str, Any],
    np,
) -> list[dict[str, Any]]:
    target_line_ids = [target.line_id for target in targets]
    target_shabad_ids = [target.shabad_id for target in targets]
    target_features = normalize_rows(target_features, np=np)
    predictions: list[dict[str, Any]] = []
    for example in examples:
        audio_feature = feature_by_example_id[example.example_id].reshape(1, -1)
        projected = project_audio_feature(audio_feature, projection=projection, np=np)
        scores = projected @ target_features.T
        order = np.argsort(-scores[0])
        top_line_indices = order[: min(10, len(target_line_ids))]
        top_line_ids = [target_line_ids[index] for index in top_line_indices]
        top_line_shabad_ids = [target_shabad_ids[index] for index in top_line_indices]
        top_line_scores = [float(scores[0, index]) for index in top_line_indices]
        top_shabad_ids = _unique_ordered(
            target_shabad_ids[index]
            for index in order[: min(50, len(target_shabad_ids))]
        )[:10]
        predictions.append(
            {
                "example_id": example.example_id,
                "recording_id": example.recording_id,
                "video_id": example.video_id,
                "split": example.split,
                "gold_line_id": example.line_id,
                "gold_shabad_id": example.shabad_id,
                "predictions": [
                    {
                        "line_id": line_id,
                        "shabad_id": shabad_id,
                        "score": score,
                    }
                    for line_id, shabad_id, score in zip(
                        top_line_ids,
                        top_line_shabad_ids,
                        top_line_scores,
                    )
                ],
                "top_shabad_ids": top_shabad_ids,
            }
        )
    return predictions


def project_audio_feature(feature, *, projection: dict[str, Any], np):
    x = (feature.astype(np.float64) - projection["x_mean"]) / projection["x_std"]
    x_aug = np.hstack([x, np.ones((x.shape[0], 1), dtype=np.float64)])
    return normalize_rows(x_aug @ projection["weights"], np=np)


def normalize_rows(matrix, *, np):
    return matrix / (np.linalg.norm(matrix, axis=1, keepdims=True) + 1e-12)


def target_stats(targets: list[CanonicalLineTarget]) -> dict[str, Any]:
    return {
        "line_targets": len(targets),
        "shabads": len({target.shabad_id for target in targets}),
        "rahao_or_refrain_targets": sum(1 for target in targets if target.is_refrain),
        "avg_units_per_line": (
            sum(len(target.unit_ids) for target in targets) / len(targets)
            if targets
            else 0.0
        ),
    }


def _unique_ordered(values) -> list[str]:
    seen: set[str] = set()
    output: list[str] = []
    for value in values:
        if value in seen:
            continue
        seen.add(value)
        output.append(value)
    return output


def attach_seen_line_flags(
    predictions: list[dict[str, Any]],
    *,
    train_line_ids: set[str],
) -> list[dict[str, Any]]:
    flagged: list[dict[str, Any]] = []
    for prediction in predictions:
        item = dict(prediction)
        item["line_seen_in_train"] = item["gold_line_id"] in train_line_ids
        flagged.append(item)
    return flagged


def render_full_corpus_markdown(report: dict[str, Any]) -> str:
    lines = [
        "# Full-Corpus Canonical Retrieval Harness",
        "",
        f"Source: `{report['summary']['source']}`",
        f"Canonical line targets: `{report['summary']['canonical_targets']}`",
        f"Train examples: `{report['summary']['train_examples']}`",
        f"Test examples: `{report['summary']['test_examples']}`",
        "",
    ]
    lines.append(render_canonical_retrieval_markdown(report["results"]).rstrip())
    lines.extend(["", "## Notes", ""])
    lines.extend(f"- {note}" for note in report.get("notes", []))
    lines.append("")
    return "\n".join(lines)


def _numpy():
    try:
        import numpy as np
    except ImportError as exc:
        raise SystemExit(
            "This script needs numpy. Run with: "
            "PYTHONPATH=src uv run --python 3.11 --with numpy python "
            "scripts/evaluate_full_corpus_canonical_retrieval.py"
        ) from exc
    return np


if __name__ == "__main__":
    main()
