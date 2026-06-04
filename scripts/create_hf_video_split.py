#!/usr/bin/env python3
from __future__ import annotations

import argparse
import csv
import json
import random
from collections import Counter, defaultdict
from dataclasses import dataclass
from pathlib import Path
from typing import Any


DEFAULT_SOURCE = "surindersinghssj/gurbani-kirtan-yt-captions-300h-canonical"


@dataclass(frozen=True)
class Example:
    recording_id: str
    shabad_id: str
    line_id: str
    video_id: str
    duration_s: float


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Create a held-out-video train/test split for imported Khoji HF clips."
    )
    parser.add_argument(
        "--recordings",
        type=Path,
        default=Path("data/phase1/recordings/manifest.jsonl"),
    )
    parser.add_argument("--source", default=DEFAULT_SOURCE)
    parser.add_argument(
        "--output",
        type=Path,
        default=Path("data/phase1/splits/hf_canonical_video_split.json"),
    )
    parser.add_argument("--test-fraction", type=float, default=0.2)
    parser.add_argument("--seed", type=int, default=13)
    args = parser.parse_args()

    examples = load_examples(args.recordings, source=args.source)
    if not examples:
        raise SystemExit("No labeled examples found")
    split = build_video_split(
        examples,
        source=args.source,
        recordings_path=args.recordings,
        test_fraction=args.test_fraction,
        seed=args.seed,
    )
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(split, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(split["summary"], ensure_ascii=False, indent=2))
    print(f"\nWrote {args.output}")


def load_examples(recording_manifest_path: Path, *, source: str) -> list[Example]:
    root = recording_manifest_path.parent
    examples: list[Example] = []
    for raw in recording_manifest_path.read_text(encoding="utf-8").splitlines():
        if not raw.strip():
            continue
        recording = json.loads(raw)
        if source and recording.get("source") != source:
            continue
        notes = parse_notes(recording.get("notes", ""))
        video_id = str(notes.get("video_id", ""))
        if not video_id:
            continue
        label_path = root / (
            recording.get("line_labels_path")
            or f"{recording['recording_id']}.line_labels.tsv"
        )
        if not label_path.exists():
            continue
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
                start_s = parse_float(row.get("start_s"), default=0.0)
                end_s = parse_float(row.get("end_s"), default=recording["duration_ms"] / 1000)
                if end_s <= start_s:
                    continue
                examples.append(
                    Example(
                        recording_id=recording["recording_id"],
                        shabad_id=shabad_id,
                        line_id=line_id,
                        video_id=video_id,
                        duration_s=end_s - start_s,
                    )
                )
    return examples


def build_video_split(
    examples: list[Example],
    *,
    source: str,
    recordings_path: Path,
    test_fraction: float,
    seed: int,
) -> dict[str, Any]:
    videos = sorted({example.video_id for example in examples})
    target_test_count = max(1, round(len(examples) * test_fraction))
    rng = random.Random(seed)
    selected_test_videos: set[str] = set()

    while len(examples_for_videos(examples, selected_test_videos)) < target_test_count:
        candidates = [video for video in videos if video not in selected_test_videos]
        if not candidates:
            break
        scored = []
        for video in candidates:
            candidate_set = selected_test_videos | {video}
            summary = split_quality(examples, candidate_set)
            video_count = sum(1 for example in examples if example.video_id == video)
            too_large_penalty = max(0, summary["test_examples"] - target_test_count)
            score = (
                summary["test_line_seen_in_train_examples"],
                summary["test_shabad_seen_in_train_examples"],
                -too_large_penalty,
                -video_count,
                rng.random(),
            )
            scored.append((score, video))
        scored.sort(reverse=True)
        selected_test_videos.add(scored[0][1])
        if len(selected_test_videos) == len(videos):
            break

    train_examples = [
        example for example in examples if example.video_id not in selected_test_videos
    ]
    test_examples = examples_for_videos(examples, selected_test_videos)
    split_summary = split_quality(examples, selected_test_videos)
    split_summary.update(
        {
            "source": source,
            "recordings_manifest": str(recordings_path),
            "split_kind": "held_out_video",
            "seed": seed,
            "target_test_fraction": test_fraction,
            "total_examples": len(examples),
            "train_examples": len(train_examples),
            "test_examples": len(test_examples),
            "train_videos": len({example.video_id for example in train_examples}),
            "test_videos": len(selected_test_videos),
            "train_unique_shabads": len({example.shabad_id for example in train_examples}),
            "test_unique_shabads": len({example.shabad_id for example in test_examples}),
            "train_unique_lines": len({example.line_id for example in train_examples}),
            "test_unique_lines": len({example.line_id for example in test_examples}),
        }
    )
    return {
        "summary": split_summary,
        "splits": {
            "train": sorted({example.recording_id for example in train_examples}),
            "test": sorted({example.recording_id for example in test_examples}),
        },
        "videos": {
            "train": sorted({example.video_id for example in train_examples}),
            "test": sorted(selected_test_videos),
        },
        "video_stats": video_stats(examples),
    }


def split_quality(examples: list[Example], test_videos: set[str]) -> dict[str, Any]:
    train = [example for example in examples if example.video_id not in test_videos]
    test = [example for example in examples if example.video_id in test_videos]
    train_lines = {example.line_id for example in train}
    train_shabads = {example.shabad_id for example in train}
    return {
        "test_examples": len(test),
        "test_line_seen_in_train_examples": sum(
            1 for example in test if example.line_id in train_lines
        ),
        "test_shabad_seen_in_train_examples": sum(
            1 for example in test if example.shabad_id in train_shabads
        ),
        "test_unique_lines_seen_in_train": len(
            {example.line_id for example in test if example.line_id in train_lines}
        ),
        "test_unique_shabads_seen_in_train": len(
            {example.shabad_id for example in test if example.shabad_id in train_shabads}
        ),
    }


def examples_for_videos(examples: list[Example], video_ids: set[str]) -> list[Example]:
    return [example for example in examples if example.video_id in video_ids]


def video_stats(examples: list[Example]) -> dict[str, Any]:
    grouped: dict[str, list[Example]] = defaultdict(list)
    for example in examples:
        grouped[example.video_id].append(example)
    stats = {}
    for video_id, rows in sorted(grouped.items()):
        stats[video_id] = {
            "examples": len(rows),
            "duration_s": round(sum(example.duration_s for example in rows), 3),
            "unique_shabads": len({example.shabad_id for example in rows}),
            "unique_lines": len({example.line_id for example in rows}),
            "top_shabads": Counter(example.shabad_id for example in rows).most_common(5),
            "top_lines": Counter(example.line_id for example in rows).most_common(5),
        }
    return stats


def parse_notes(value: str) -> dict[str, Any]:
    if not value:
        return {}
    try:
        parsed = json.loads(value)
    except json.JSONDecodeError:
        return {}
    return parsed if isinstance(parsed, dict) else {}


def parse_float(value: Any, *, default: float) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


if __name__ == "__main__":
    main()
