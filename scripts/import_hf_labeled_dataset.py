#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
import sys
from dataclasses import asdict
from pathlib import Path

from khoji.hf_labeled_import import (
    DEFAULT_DATASET,
    download_dataset_file,
    import_hf_labeled_audio,
    import_local_parquet_labeled_audio,
)


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Import timestamped Hugging Face Gurbani audio rows into the Khoji labeler."
    )
    parser.add_argument("--dataset", default=DEFAULT_DATASET)
    parser.add_argument("--config", default="default")
    parser.add_argument("--split", default="train")
    parser.add_argument("--offset", type=int, default=0)
    parser.add_argument("--limit", type=int, default=20)
    parser.add_argument(
        "--parquet",
        type=Path,
        help="Read rows from a local parquet shard instead of the Hugging Face rows API.",
    )
    parser.add_argument(
        "--download-shard",
        default="",
        help="Download this dataset repo path first, e.g. data/train-00000-of-00129.parquet.",
    )
    parser.add_argument(
        "--download-dir",
        type=Path,
        default=Path("/Volumes/Yuvi/khoji/hf-datasets"),
        help="Directory for downloaded dataset shards.",
    )
    parser.add_argument("--min-match-score", type=float, default=0.95)
    parser.add_argument(
        "--allow-multi-line",
        action="store_true",
        help="Allow rows with multiple canonical line IDs; the first line is used for the review label.",
    )
    parser.add_argument("--force", action="store_true")
    parser.add_argument("--corpus", type=Path, default=Path("data/shabados/sggs.jsonl"))
    parser.add_argument(
        "--recordings",
        type=Path,
        default=Path("data/phase1/recordings/manifest.jsonl"),
    )
    args = parser.parse_args()

    parquet_path = args.parquet
    if args.download_shard:
        parquet_path = download_dataset_file(
            dataset=args.dataset,
            repo_path=args.download_shard,
            output_path=args.download_dir / args.dataset / args.download_shard,
            force=args.force,
        )
        print(f"Downloaded shard: {parquet_path}")

    try:
        if parquet_path:
            summary = import_local_parquet_labeled_audio(
                parquet_path=parquet_path,
                dataset=args.dataset,
                split=args.split,
                offset=args.offset,
                limit=args.limit,
                min_match_score=args.min_match_score,
                single_line_only=not args.allow_multi_line,
                force=args.force,
                corpus_path=args.corpus,
                recording_manifest_path=args.recordings,
            )
        else:
            summary = import_hf_labeled_audio(
                dataset=args.dataset,
                config=args.config,
                split=args.split,
                offset=args.offset,
                limit=args.limit,
                min_match_score=args.min_match_score,
                single_line_only=not args.allow_multi_line,
                force=args.force,
                corpus_path=args.corpus,
                recording_manifest_path=args.recordings,
            )
    except RuntimeError as exc:
        print(f"Import failed: {exc}", file=sys.stderr)
        raise SystemExit(1) from exc
    print(json.dumps(asdict(summary), ensure_ascii=False, indent=2, default=str))
    if summary.recording_ids:
        first_id = summary.recording_ids[0]
        print(f"\nOpen: http://127.0.0.1:8766/labeler?recording_id={first_id}")


if __name__ == "__main__":
    main()
