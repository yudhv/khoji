#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
import time
from collections import Counter
from pathlib import Path
from typing import Any

from khoji.gurmukhi_units import (
    DEFAULT_GURMUKHI_UNITS_PATH,
    load_gurmukhi_unit_records,
)
from khoji.youtube_caption_teacher import (
    CaptionToken,
    _caption_shabad_vote_index,
    proposal_review_tier,
    sanitize_caption_tokens_by_local_shabad_windows,
)

from evaluate_audio_sanitizer_calibration import (
    DEFAULT_RUN_DIR,
    DEFAULT_SOURCE_ROOT,
    _build_summary,
    _evaluate_window,
    _latest_by_id,
    _read_jsonl,
)


def main() -> int:
    parser = argparse.ArgumentParser(
        description=(
            "Benchmark local shabad window sizes against blind Gemini calibration "
            "transcripts."
        )
    )
    parser.add_argument("--video-id", action="append", required=True)
    parser.add_argument(
        "--window-seconds",
        action="append",
        type=int,
        default=[],
        help="Repeat for each window size; defaults to 30, 60, 90, 120, and 180.",
    )
    parser.add_argument("--run-dir", type=Path, default=DEFAULT_RUN_DIR)
    parser.add_argument("--source-root", type=Path, default=DEFAULT_SOURCE_ROOT)
    parser.add_argument("--units", type=Path, default=DEFAULT_GURMUKHI_UNITS_PATH)
    parser.add_argument("--timing-padding-seconds", type=float, default=2.0)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()

    window_seconds = args.window_seconds or [30, 60, 90, 120, 180]
    if any(value <= 0 for value in window_seconds):
        raise SystemExit("--window-seconds values must be positive")

    manifest = [
        row
        for row in _read_jsonl(args.run_dir / "windows.jsonl")
        if row["video_id"] in set(args.video_id)
    ]
    results = _latest_by_id(
        _read_jsonl(args.run_dir / "standard_results.jsonl"),
        key="window_id",
    )
    records = load_gurmukhi_unit_records(args.units)
    vote_index = _caption_shabad_vote_index(records)
    timing_padding_ms = round(args.timing_padding_seconds * 1000)

    variants: list[dict[str, Any]] = []
    for seconds in window_seconds:
        started_at = time.time()
        all_rows: list[dict[str, Any]] = []
        review_tiers: Counter[str] = Counter()
        statuses: Counter[str] = Counter()
        for video_id in args.video_id:
            token_rows = _read_jsonl(
                args.source_root / video_id / "caption_tokens.jsonl"
            )
            tokens = [CaptionToken(**row) for row in token_rows]
            proposals = sanitize_caption_tokens_by_local_shabad_windows(
                tokens,
                records,
                window_ms=seconds * 1000,
            )
            proposal_rows = [proposal.to_dict() for proposal in proposals]
            review_tiers.update(proposal_review_tier(row) for row in proposal_rows)
            statuses.update(str(row["status"]) for row in proposal_rows)
            for window in manifest:
                if window["video_id"] != video_id:
                    continue
                all_rows.append(
                    _evaluate_window(
                        window,
                        results.get(str(window["window_id"])),
                        token_rows,
                        proposal_rows,
                        vote_index=vote_index,
                        timing_padding_ms=timing_padding_ms,
                    )
                )

        variants.append(
            {
                "window_seconds": seconds,
                "elapsed_seconds": round(time.time() - started_at, 3),
                "review_tier_counts": dict(sorted(review_tiers.items())),
                "proposal_status_counts": dict(sorted(statuses.items())),
                "evaluation": _build_summary(all_rows),
            }
        )
        print(
            json.dumps(
                {
                    "window_seconds": seconds,
                    "elapsed_seconds": variants[-1]["elapsed_seconds"],
                    "review_tier_counts": variants[-1]["review_tier_counts"],
                    "overall": variants[-1]["evaluation"]["overall"],
                },
                ensure_ascii=False,
            ),
            flush=True,
        )

    payload = {
        "video_ids": args.video_id,
        "run_dir": str(args.run_dir),
        "source_root": str(args.source_root),
        "units": str(args.units),
        "timing_padding_seconds": args.timing_padding_seconds,
        "variants": variants,
    }
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(
            json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
    print(json.dumps(payload, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
