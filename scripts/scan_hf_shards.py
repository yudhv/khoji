#!/usr/bin/env python3
from __future__ import annotations

import argparse
import glob
import json
import math
import random
import re
from collections import Counter, defaultdict
from dataclasses import dataclass
from pathlib import Path
from typing import Any


DEFAULT_DATASET = "surindersinghssj/gurbani-kirtan-yt-captions-300h-canonical"
DEFAULT_PARQUET_GLOB = (
    "/Volumes/Yuvi/khoji/hf-datasets/"
    "surindersinghssj/gurbani-kirtan-yt-captions-300h-canonical/"
    "data/train-*.parquet"
)
METADATA_COLUMNS = [
    "clip_id",
    "start_s",
    "end_s",
    "duration_s",
    "video_id",
    "canonical_shabad_id",
    "canonical_line_ids",
    "canonical_match_score",
    "decision",
    "caption_lang",
    "is_simran",
]


@dataclass(frozen=True)
class CorpusIndex:
    shabads_by_key: dict[str, str]
    lines_by_key: dict[str, tuple[str, str]]


@dataclass(frozen=True)
class Example:
    clip_id: str
    shard: str
    row_index: int
    video_id: str
    shabad_id: str
    line_id: str
    duration_s: float
    match_score: float | None
    decision: str
    caption_lang: str
    is_simran: bool


def main() -> None:
    parser = argparse.ArgumentParser(
        description=(
            "Scan local Hugging Face Gurbani parquet shards using metadata only, "
            "then report split/import planning diagnostics without extracting audio."
        )
    )
    parser.add_argument("--parquet-glob", default=DEFAULT_PARQUET_GLOB)
    parser.add_argument("--dataset", default=DEFAULT_DATASET)
    parser.add_argument("--corpus", type=Path, default=Path("data/shabados/sggs.jsonl"))
    parser.add_argument("--min-match-score", type=float, default=0.95)
    parser.add_argument(
        "--allow-multi-line",
        action="store_true",
        help="Accept rows with multiple canonical line IDs. The first resolved line is used.",
    )
    parser.add_argument("--test-fraction", type=float, default=0.2)
    parser.add_argument("--seed", type=int, default=13)
    parser.add_argument(
        "--current-split",
        type=Path,
        default=Path("data/phase1/splits/hf_canonical_video_split.json"),
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=Path("data/phase1/splits/hf_shard_scan_report.json"),
    )
    parser.add_argument(
        "--md-output",
        type=Path,
        default=Path("data/phase1/splits/hf_shard_scan_report.md"),
    )
    args = parser.parse_args()

    paths = [Path(path) for path in sorted(glob.glob(args.parquet_glob))]
    if not paths:
        raise SystemExit(f"No parquet shards matched: {args.parquet_glob}")

    corpus = load_corpus_index(args.corpus)
    scan = scan_parquet_shards(
        paths,
        corpus=corpus,
        min_match_score=args.min_match_score,
        single_line_only=not args.allow_multi_line,
    )
    report = build_report(
        scan,
        dataset=args.dataset,
        parquet_glob=args.parquet_glob,
        min_match_score=args.min_match_score,
        single_line_only=not args.allow_multi_line,
        test_fraction=args.test_fraction,
        seed=args.seed,
        current_split_path=args.current_split,
    )

    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    args.md_output.parent.mkdir(parents=True, exist_ok=True)
    args.md_output.write_text(render_markdown_report(report), encoding="utf-8")
    print(json.dumps(report["summary"], ensure_ascii=False, indent=2))
    print(f"\nWrote {args.output}")
    print(f"Wrote {args.md_output}")


def load_corpus_index(path: Path) -> CorpusIndex:
    shabads_by_key: dict[str, str] = {}
    lines_by_key: dict[str, tuple[str, str]] = {}
    with path.open(encoding="utf-8") as file:
        for raw in file:
            if not raw.strip():
                continue
            shabad = json.loads(raw)
            shabad_id = str(shabad["shabad_id"])
            shabads_by_key[shabad_id] = shabad_id
            original_shabad_id = str(shabad.get("metadata", {}).get("original_shabad_id") or "")
            if original_shabad_id:
                shabads_by_key[original_shabad_id] = shabad_id
                shabads_by_key[f"SGGS:{original_shabad_id}"] = shabad_id
            for line in shabad.get("lines", []):
                line_id = str(line["line_id"])
                lines_by_key[line_id] = (line_id, shabad_id)
                original_line_id = str(line.get("metadata", {}).get("original_line_id") or "")
                if original_line_id:
                    lines_by_key[original_line_id] = (line_id, shabad_id)
                    lines_by_key[f"SGGS:{original_line_id}"] = (line_id, shabad_id)
    return CorpusIndex(shabads_by_key=shabads_by_key, lines_by_key=lines_by_key)


def scan_parquet_shards(
    paths: list[Path],
    *,
    corpus: CorpusIndex,
    min_match_score: float,
    single_line_only: bool,
) -> dict[str, Any]:
    try:
        import pyarrow.parquet as pq
    except ImportError as exc:
        raise RuntimeError(
            "Scanning parquet shards requires pyarrow. "
            "Run with uv or install pyarrow in the active Python environment."
        ) from exc

    examples: list[Example] = []
    skipped = Counter()
    shard_rows: dict[str, int] = {}
    shard_skipped: dict[str, Counter[str]] = {}

    for path in paths:
        parquet_file = pq.ParquetFile(path)
        schema_columns = set(parquet_file.schema_arrow.names)
        columns = [column for column in METADATA_COLUMNS if column in schema_columns]
        shard_name = path.name
        shard_rows[shard_name] = 0
        shard_skipped[shard_name] = Counter()
        row_offset = 0

        for batch in parquet_file.iter_batches(batch_size=2048, columns=columns):
            rows = batch.to_pylist()
            for row in rows:
                reason_or_example = row_to_example(
                    row,
                    shard=shard_name,
                    row_index=row_offset,
                    corpus=corpus,
                    min_match_score=min_match_score,
                    single_line_only=single_line_only,
                )
                if isinstance(reason_or_example, Example):
                    examples.append(reason_or_example)
                else:
                    skipped[reason_or_example] += 1
                    shard_skipped[shard_name][reason_or_example] += 1
                row_offset += 1
            shard_rows[shard_name] += len(rows)

    return {
        "examples": examples,
        "skipped": skipped,
        "shard_rows": shard_rows,
        "shard_skipped": shard_skipped,
    }


def row_to_example(
    row: dict[str, Any],
    *,
    shard: str,
    row_index: int,
    corpus: CorpusIndex,
    min_match_score: float,
    single_line_only: bool,
) -> Example | str:
    video_id = str(row.get("video_id") or "").strip()
    if not video_id:
        return "no_video_id"

    line_ids = canonical_line_ids(row)
    if not line_ids:
        return "no_canonical_line"
    if single_line_only and len(line_ids) != 1:
        return "multi_line"

    score = optional_float(row.get("canonical_match_score"))
    if score is not None and score < min_match_score:
        return "low_match_score"

    resolved_line = None
    for line_id in line_ids:
        resolved_line = resolve_line_id(line_id, corpus)
        if resolved_line is not None:
            break
    if resolved_line is None:
        return "unresolved_line"
    line_id, line_shabad_id = resolved_line

    row_shabad_id = str(row.get("canonical_shabad_id") or "").strip()
    resolved_shabad_id = resolve_shabad_id(row_shabad_id, corpus) if row_shabad_id else None
    if resolved_shabad_id is not None and resolved_shabad_id != line_shabad_id:
        return "shabad_mismatch"

    duration_s = duration_seconds(row)
    if duration_s <= 0:
        return "non_positive_duration"

    clip_id = str(row.get("clip_id") or f"{video_id}_{row_index}").strip()
    return Example(
        clip_id=clip_id,
        shard=shard,
        row_index=row_index,
        video_id=video_id,
        shabad_id=resolved_shabad_id or line_shabad_id,
        line_id=line_id,
        duration_s=duration_s,
        match_score=score,
        decision=str(row.get("decision") or ""),
        caption_lang=str(row.get("caption_lang") or ""),
        is_simran=bool(row.get("is_simran") or False),
    )


def canonical_line_ids(row: dict[str, Any]) -> list[str]:
    raw = row.get("canonical_line_ids")
    if isinstance(raw, list):
        return [str(value) for value in raw if str(value)]
    if isinstance(raw, tuple):
        return [str(value) for value in raw if str(value)]
    if isinstance(raw, str) and raw.strip():
        try:
            parsed = json.loads(raw)
        except json.JSONDecodeError:
            parsed = [part.strip() for part in re.split(r"[,| ]+", raw) if part.strip()]
        if isinstance(parsed, list):
            return [str(value) for value in parsed if str(value)]
    return []


def resolve_line_id(raw_line_id: str, corpus: CorpusIndex) -> tuple[str, str] | None:
    raw_line_id = raw_line_id.strip()
    if not raw_line_id:
        return None
    if raw_line_id in corpus.lines_by_key:
        return corpus.lines_by_key[raw_line_id]
    prefixed = raw_line_id if raw_line_id.startswith("SGGS:") else f"SGGS:{raw_line_id}"
    return corpus.lines_by_key.get(prefixed)


def resolve_shabad_id(raw_shabad_id: str, corpus: CorpusIndex) -> str | None:
    raw_shabad_id = raw_shabad_id.strip()
    if not raw_shabad_id:
        return None
    if raw_shabad_id in corpus.shabads_by_key:
        return corpus.shabads_by_key[raw_shabad_id]
    prefixed = raw_shabad_id if raw_shabad_id.startswith("SGGS:") else f"SGGS:{raw_shabad_id}"
    return corpus.shabads_by_key.get(prefixed)


def duration_seconds(row: dict[str, Any]) -> float:
    duration_s = optional_float(row.get("duration_s"))
    if duration_s is not None:
        return duration_s
    start_s = optional_float(row.get("start_s"))
    end_s = optional_float(row.get("end_s"))
    if start_s is not None and end_s is not None and end_s > start_s:
        return end_s - start_s
    return 0.0


def optional_float(value: Any) -> float | None:
    if value in {None, ""}:
        return None
    try:
        parsed = float(value)
    except (TypeError, ValueError):
        return None
    if math.isnan(parsed):
        return None
    return parsed


def build_report(
    scan: dict[str, Any],
    *,
    dataset: str,
    parquet_glob: str,
    min_match_score: float,
    single_line_only: bool,
    test_fraction: float,
    seed: int,
    current_split_path: Path,
) -> dict[str, Any]:
    examples: list[Example] = scan["examples"]
    skipped: Counter[str] = scan["skipped"]
    shard_rows: dict[str, int] = scan["shard_rows"]
    shard_skipped: dict[str, Counter[str]] = scan["shard_skipped"]

    videos = sorted({example.video_id for example in examples})
    lines_by_video = group_values(examples, "video_id", "line_id")
    shabads_by_video = group_values(examples, "video_id", "shabad_id")
    line_video_counts = Counter()
    shabad_video_counts = Counter()
    for values in lines_by_video.values():
        line_video_counts.update(values)
    for values in shabads_by_video.values():
        shabad_video_counts.update(values)

    split = plan_video_split(
        examples,
        test_fraction=test_fraction,
        seed=seed,
    )
    current_split = load_current_split(current_split_path)
    current_split_summary = summarize_current_split_overlap(examples, current_split)

    shard_stats = []
    for shard_name in sorted(shard_rows):
        shard_examples = [example for example in examples if example.shard == shard_name]
        shard_stats.append(
            {
                "shard": shard_name,
                "rows": shard_rows[shard_name],
                "eligible_examples": len(shard_examples),
                "skipped": dict(sorted(shard_skipped[shard_name].items())),
                "unique_videos": len({example.video_id for example in shard_examples}),
                "unique_shabads": len({example.shabad_id for example in shard_examples}),
                "unique_lines": len({example.line_id for example in shard_examples}),
                "duration_s": round(sum(example.duration_s for example in shard_examples), 3),
                "cross_video_line_examples": sum(
                    1 for example in shard_examples if line_video_counts[example.line_id] >= 2
                ),
                "cross_video_shabad_examples": sum(
                    1
                    for example in shard_examples
                    if shabad_video_counts[example.shabad_id] >= 2
                ),
                "top_videos": Counter(example.video_id for example in shard_examples).most_common(5),
            }
        )

    video_stats = []
    for video_id in videos:
        rows = [example for example in examples if example.video_id == video_id]
        video_stats.append(
            {
                "video_id": video_id,
                "examples": len(rows),
                "duration_s": round(sum(example.duration_s for example in rows), 3),
                "unique_shabads": len({example.shabad_id for example in rows}),
                "unique_lines": len({example.line_id for example in rows}),
                "cross_video_line_examples": sum(
                    1 for example in rows if line_video_counts[example.line_id] >= 2
                ),
                "cross_video_shabad_examples": sum(
                    1 for example in rows if shabad_video_counts[example.shabad_id] >= 2
                ),
                "top_shabads": Counter(example.shabad_id for example in rows).most_common(5),
                "top_lines": Counter(example.line_id for example in rows).most_common(5),
            }
        )
    video_stats.sort(
        key=lambda item: (
            item["cross_video_line_examples"],
            item["cross_video_shabad_examples"],
            item["examples"],
        ),
        reverse=True,
    )

    summary = {
        "dataset": dataset,
        "parquet_glob": parquet_glob,
        "shards": len(shard_rows),
        "total_rows": sum(shard_rows.values()),
        "eligible_examples": len(examples),
        "skipped": dict(sorted(skipped.items())),
        "unique_videos": len(videos),
        "unique_shabads": len({example.shabad_id for example in examples}),
        "unique_lines": len({example.line_id for example in examples}),
        "total_duration_s": round(sum(example.duration_s for example in examples), 3),
        "line_classes_seen_in_2plus_videos": sum(
            1 for count in line_video_counts.values() if count >= 2
        ),
        "shabad_classes_seen_in_2plus_videos": sum(
            1 for count in shabad_video_counts.values() if count >= 2
        ),
        "examples_with_lines_seen_in_2plus_videos": sum(
            1 for example in examples if line_video_counts[example.line_id] >= 2
        ),
        "examples_with_shabads_seen_in_2plus_videos": sum(
            1 for example in examples if shabad_video_counts[example.shabad_id] >= 2
        ),
        "min_match_score": min_match_score,
        "single_line_only": single_line_only,
    }

    return {
        "summary": summary,
        "planned_split": split,
        "current_split_overlap": current_split_summary,
        "shards": shard_stats,
        "videos": video_stats,
        "top_lines_by_video_count": line_video_counts.most_common(25),
        "top_shabads_by_video_count": shabad_video_counts.most_common(25),
    }


def group_values(examples: list[Example], key_name: str, value_name: str) -> dict[str, set[str]]:
    grouped: dict[str, set[str]] = defaultdict(set)
    for example in examples:
        key = getattr(example, key_name)
        value = getattr(example, value_name)
        grouped[key].add(value)
    return grouped


def plan_video_split(
    examples: list[Example],
    *,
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
            quality = split_quality(examples, candidate_set)
            video_count = sum(1 for example in examples if example.video_id == video)
            too_large_penalty = max(0, quality["test_examples"] - target_test_count)
            score = (
                quality["test_line_seen_in_train_examples"],
                quality["test_shabad_seen_in_train_examples"],
                -too_large_penalty,
                -video_count,
                rng.random(),
            )
            scored.append((score, video))
        scored.sort(reverse=True)
        selected_test_videos.add(scored[0][1])
        if len(selected_test_videos) == len(videos):
            break

    quality = split_quality(examples, selected_test_videos)
    train_examples = [example for example in examples if example.video_id not in selected_test_videos]
    test_examples = examples_for_videos(examples, selected_test_videos)
    quality.update(
        {
            "seed": seed,
            "target_test_fraction": test_fraction,
            "train_examples": len(train_examples),
            "train_videos": len({example.video_id for example in train_examples}),
            "test_videos": len(selected_test_videos),
            "train_unique_lines": len({example.line_id for example in train_examples}),
            "test_unique_lines": len({example.line_id for example in test_examples}),
            "train_unique_shabads": len({example.shabad_id for example in train_examples}),
            "test_unique_shabads": len({example.shabad_id for example in test_examples}),
        }
    )
    return {
        "summary": quality,
        "videos": {
            "train": sorted({example.video_id for example in train_examples}),
            "test": sorted(selected_test_videos),
        },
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


def load_current_split(path: Path) -> dict[str, set[str]]:
    if not path.exists():
        return {}
    payload = json.loads(path.read_text(encoding="utf-8"))
    videos = payload.get("videos", {})
    return {
        "train": set(videos.get("train", [])),
        "test": set(videos.get("test", [])),
    }


def summarize_current_split_overlap(
    examples: list[Example],
    current_split: dict[str, set[str]],
) -> dict[str, Any]:
    if not current_split:
        return {}
    test_videos = current_split.get("test", set())
    summary = split_quality(examples, test_videos)
    summary.update(
        {
            "train_videos": len(current_split.get("train", set())),
            "test_videos": len(test_videos),
        }
    )
    return summary


def render_markdown_report(report: dict[str, Any]) -> str:
    summary = report["summary"]
    planned = report["planned_split"]["summary"]
    current = report.get("current_split_overlap") or {}
    lines = [
        "# HF Gurbani Shard Scan Report",
        "",
        "## Summary",
        "",
        f"- Dataset: `{summary['dataset']}`",
        f"- Shards scanned: `{summary['shards']}`",
        f"- Total parquet rows: `{summary['total_rows']}`",
        f"- Eligible single-line examples: `{summary['eligible_examples']}`",
        f"- Unique videos: `{summary['unique_videos']}`",
        f"- Unique shabads: `{summary['unique_shabads']}`",
        f"- Unique lines: `{summary['unique_lines']}`",
        f"- Total eligible duration: `{summary['total_duration_s']}` seconds",
        f"- Line classes seen in 2+ videos: `{summary['line_classes_seen_in_2plus_videos']}`",
        f"- Shabad classes seen in 2+ videos: `{summary['shabad_classes_seen_in_2plus_videos']}`",
        f"- Examples whose line appears in 2+ videos: `{summary['examples_with_lines_seen_in_2plus_videos']}`",
        f"- Examples whose shabad appears in 2+ videos: `{summary['examples_with_shabads_seen_in_2plus_videos']}`",
        "",
        "Skipped rows:",
        "",
    ]
    for reason, count in summary["skipped"].items():
        lines.append(f"- `{reason}`: `{count}`")

    lines.extend(
        [
            "",
            "## Planned Held-Out Video Split",
            "",
            f"- Train videos: `{planned['train_videos']}`",
            f"- Test videos: `{planned['test_videos']}`",
            f"- Train examples: `{planned['train_examples']}`",
            f"- Test examples: `{planned['test_examples']}`",
            f"- Test examples with line seen in train: `{planned['test_line_seen_in_train_examples']}`",
            f"- Test examples with shabad seen in train: `{planned['test_shabad_seen_in_train_examples']}`",
            f"- Test unique lines seen in train: `{planned['test_unique_lines_seen_in_train']}`",
            f"- Test unique shabads seen in train: `{planned['test_unique_shabads_seen_in_train']}`",
            "",
        ]
    )
    if current:
        lines.extend(
            [
                "## Current Split Overlap",
                "",
                f"- Test videos: `{current['test_videos']}`",
                f"- Test examples: `{current['test_examples']}`",
                f"- Test examples with line seen in train: `{current['test_line_seen_in_train_examples']}`",
                f"- Test examples with shabad seen in train: `{current['test_shabad_seen_in_train_examples']}`",
                f"- Test unique lines seen in train: `{current['test_unique_lines_seen_in_train']}`",
                f"- Test unique shabads seen in train: `{current['test_unique_shabads_seen_in_train']}`",
                "",
            ]
        )

    lines.extend(["## Shards", ""])
    for shard in report["shards"]:
        lines.extend(
            [
                f"### {shard['shard']}",
                "",
                f"- Rows: `{shard['rows']}`",
                f"- Eligible examples: `{shard['eligible_examples']}`",
                f"- Unique videos: `{shard['unique_videos']}`",
                f"- Unique shabads: `{shard['unique_shabads']}`",
                f"- Unique lines: `{shard['unique_lines']}`",
                f"- Cross-video line examples: `{shard['cross_video_line_examples']}`",
                f"- Cross-video shabad examples: `{shard['cross_video_shabad_examples']}`",
                "",
            ]
        )

    lines.extend(["## Best Videos For Seen-Line Evaluation", ""])
    for video in report["videos"][:15]:
        lines.extend(
            [
                f"- `{video['video_id']}`: {video['examples']} examples, "
                f"{video['cross_video_line_examples']} cross-video line examples, "
                f"{video['cross_video_shabad_examples']} cross-video shabad examples",
            ]
        )

    lines.extend(["", "## Top Cross-Video Lines", ""])
    for line_id, count in report["top_lines_by_video_count"][:15]:
        lines.append(f"- `{line_id}`: `{count}` videos")

    lines.extend(["", "## Top Cross-Video Shabads", ""])
    for shabad_id, count in report["top_shabads_by_video_count"][:15]:
        lines.append(f"- `{shabad_id}`: `{count}` videos")

    return "\n".join(lines) + "\n"


if __name__ == "__main__":
    main()
