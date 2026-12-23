#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any, Iterable

from khoji.gurmukhi_units import (
    DEFAULT_GURMUKHI_UNITS_PATH,
    load_gurmukhi_unit_records,
    tokenize_word_units,
)
from khoji.youtube_caption_teacher import (
    CaptionToken,
    _caption_shabad_vote_index,
    _infer_dominant_shabad_from_caption_tokens_with_index,
    _loose_gurmukhi_key,
)


DEFAULT_RUN_DIR = Path(
    "data/phase1/gemini_audio_teacher/calibration_20260619_20"
)
DEFAULT_SOURCE_ROOT = Path("data/phase1/youtube_caption_teacher")


def main() -> int:
    parser = argparse.ArgumentParser(
        description=(
            "Compare blind Gemini audio transcripts with raw YouTube captions and "
            "corpus-backed sanitizer output."
        )
    )
    parser.add_argument("--run-dir", type=Path, default=DEFAULT_RUN_DIR)
    parser.add_argument("--source-root", type=Path, default=DEFAULT_SOURCE_ROOT)
    parser.add_argument("--units", type=Path, default=DEFAULT_GURMUKHI_UNITS_PATH)
    parser.add_argument(
        "--output-dir",
        type=Path,
        help="Write reports here while reading blind model inputs from --run-dir.",
    )
    parser.add_argument("--timing-padding-seconds", type=float, default=2.0)
    args = parser.parse_args()

    manifest = _read_jsonl(args.run_dir / "windows.jsonl")
    results = _latest_by_id(
        _read_jsonl(args.run_dir / "standard_results.jsonl"),
        key="window_id",
    )
    video_ids = sorted({str(window["video_id"]) for window in manifest})
    source_data = {
        video_id: {
            "tokens": _read_jsonl(
                args.source_root / video_id / "caption_tokens.jsonl"
            ),
            "proposals": _read_jsonl(
                args.source_root / video_id / "canonical_alignment_proposals.jsonl"
            ),
        }
        for video_id in video_ids
    }

    records = load_gurmukhi_unit_records(args.units)
    vote_index = _caption_shabad_vote_index(records)
    rows = [
        _evaluate_window(
            window,
            results.get(str(window["window_id"])),
            source_data[str(window["video_id"])]["tokens"],
            source_data[str(window["video_id"])]["proposals"],
            vote_index=vote_index,
            timing_padding_ms=round(args.timing_padding_seconds * 1000),
        )
        for window in manifest
    ]

    output_dir = args.output_dir or args.run_dir
    output_dir.mkdir(parents=True, exist_ok=True)
    report_path = output_dir / "calibration_report.jsonl"
    summary_path = output_dir / "calibration_summary.json"
    _write_jsonl(report_path, rows)
    summary = _build_summary(rows)
    summary.update(
        {
            "run_dir": str(args.run_dir),
            "output_dir": str(output_dir),
            "source_root": str(args.source_root),
            "units": str(args.units),
            "timing_padding_seconds": args.timing_padding_seconds,
            "report_path": str(report_path),
        }
    )
    summary_path.write_text(
        json.dumps(summary, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0


def _evaluate_window(
    window: dict[str, Any],
    model_result: dict[str, Any] | None,
    tokens: list[dict[str, Any]],
    proposals: list[dict[str, Any]],
    *,
    vote_index: Any,
    timing_padding_ms: int,
) -> dict[str, Any]:
    start_ms = round(float(window["start_seconds"]) * 1000) - timing_padding_ms
    end_ms = round(float(window["end_seconds"]) * 1000) + timing_padding_ms
    window_tokens = _rows_in_time_range(tokens, start_ms, end_ms)
    window_proposals = _rows_in_time_range(proposals, start_ms, end_ms)

    raw_words = [
        word
        for token in window_tokens
        for word in tokenize_word_units(str(token.get("normalized_text") or ""))
    ]
    canonical_words = [
        word
        for proposal in window_proposals
        for word in proposal.get("canonical_words") or []
    ]
    model_words = tokenize_word_units(
        str((model_result or {}).get("heard_gurmukhi_words") or "")
    )

    raw_agreement = _sequence_agreement(model_words, raw_words)
    canonical_agreement = _sequence_agreement(model_words, canonical_words)
    raw_loose_character_agreement = _loose_character_agreement(
        model_words,
        raw_words,
    )
    canonical_loose_character_agreement = _loose_character_agreement(
        model_words,
        canonical_words,
    )
    review_tiers = Counter(
        str(proposal.get("review_tier") or "unresolved")
        for proposal in window_proposals
    )
    candidate_counts = Counter(
        str(proposal.get("candidate_shabad_id"))
        for proposal in window_proposals
        if proposal.get("candidate_shabad_id")
    )
    sanitizer_shabad_id = (
        candidate_counts.most_common(1)[0][0] if candidate_counts else ""
    )

    model_shabad_id, model_vote_counts = _model_corpus_vote(
        model_words,
        str(window["video_id"]),
        vote_index,
    )
    model_vote_ranked = sorted(
        model_vote_counts.items(),
        key=lambda item: (-item[1], item[0]),
    )
    model_vote_top = model_vote_ranked[0][1] if model_vote_ranked else 0
    model_vote_second = model_vote_ranked[1][1] if len(model_vote_ranked) > 1 else 0
    model_vote_ratio = (
        round(model_vote_top / model_vote_second, 3)
        if model_vote_second
        else None
    )
    model_corpus_decisive = bool(
        model_vote_top >= 1_000
        and (
            not model_vote_second
            or model_vote_top / model_vote_second >= 1.20
            or model_vote_top - model_vote_second >= 10_000
        )
    )
    proposal_count = len(window_proposals)
    unresolved_share = (
        review_tiers["unresolved"] / proposal_count if proposal_count else 0.0
    )
    classification = _classify_window(
        model_result=model_result,
        model_word_count=len(model_words),
        unresolved_share=unresolved_share,
        raw_agreement=raw_agreement,
        canonical_agreement=canonical_agreement,
        raw_loose_character_agreement=raw_loose_character_agreement,
        canonical_loose_character_agreement=canonical_loose_character_agreement,
        sanitizer_shabad_id=sanitizer_shabad_id,
        model_shabad_id=model_shabad_id,
        model_corpus_decisive=model_corpus_decisive,
    )

    return {
        **window,
        "model_ok": bool((model_result or {}).get("ok")),
        "model_confidence": (model_result or {}).get("confidence"),
        "model_has_intelligible_voice": (model_result or {}).get(
            "has_intelligible_voice"
        ),
        "model_finish_reason": (model_result or {}).get("finish_reason"),
        "model_error": str((model_result or {}).get("error") or ""),
        "model_heard_gurmukhi_words": " ".join(model_words),
        "model_word_count": len(model_words),
        "raw_caption_words": " ".join(raw_words),
        "raw_caption_word_count": len(raw_words),
        "canonical_sanitizer_words": " ".join(canonical_words),
        "canonical_sanitizer_word_count": len(canonical_words),
        "proposal_count": proposal_count,
        "review_tier_counts": dict(sorted(review_tiers.items())),
        "unresolved_share": round(unresolved_share, 4),
        "sanitizer_shabad_id": sanitizer_shabad_id,
        "sanitizer_candidate_counts": dict(candidate_counts.most_common(5)),
        "model_corpus_shabad_id": model_shabad_id,
        "model_corpus_vote_top": model_vote_top,
        "model_corpus_vote_second": model_vote_second,
        "model_corpus_vote_ratio": model_vote_ratio,
        "model_corpus_decisive": model_corpus_decisive,
        "model_corpus_vote_counts": dict(model_vote_ranked[:5]),
        "raw_agreement": raw_agreement,
        "canonical_agreement": canonical_agreement,
        "raw_loose_character_agreement": raw_loose_character_agreement,
        "canonical_loose_character_agreement": canonical_loose_character_agreement,
        "classification": classification,
    }


def _rows_in_time_range(
    rows: Iterable[dict[str, Any]],
    start_ms: int,
    end_ms: int,
) -> list[dict[str, Any]]:
    return [
        row
        for row in rows
        if int(row.get("token_start_ms", row.get("start_ms", 0))) < end_ms
        and int(row.get("token_end_ms", row.get("end_ms", 0))) > start_ms
    ]


def _model_corpus_vote(
    words: list[str],
    video_id: str,
    vote_index: Any,
) -> tuple[str, dict[str, int]]:
    tokens = [
        CaptionToken(
            token_id=f"{video_id}:model:{index:06d}",
            video_id=video_id,
            language="model-audio",
            token_text=word,
            normalized_text=word,
            start_ms=index,
            end_ms=index + 1,
            event_index=0,
            segment_index=index,
            token_index=index,
            event_text="",
        )
        for index, word in enumerate(words)
    ]
    return _infer_dominant_shabad_from_caption_tokens_with_index(tokens, vote_index)


def _sequence_agreement(
    model_words: list[str],
    source_words: list[str],
) -> dict[str, float | int]:
    model_keys = [_loose_gurmukhi_key(word) for word in model_words]
    source_keys = [_loose_gurmukhi_key(word) for word in source_words]
    model_keys = [key for key in model_keys if key]
    source_keys = [key for key in source_keys if key]
    lcs_length = _lcs_length(model_keys, source_keys)
    model_coverage = lcs_length / len(model_keys) if model_keys else 0.0
    source_coverage = lcs_length / len(source_keys) if source_keys else 0.0
    f1 = (
        2 * lcs_length / (len(model_keys) + len(source_keys))
        if model_keys or source_keys
        else 1.0
    )
    return {
        "lcs_words": lcs_length,
        "model_coverage": round(model_coverage, 4),
        "source_coverage": round(source_coverage, 4),
        "f1": round(f1, 4),
    }


def _loose_character_agreement(
    model_words: list[str],
    source_words: list[str],
) -> dict[str, float | int]:
    model_key = _loose_gurmukhi_key("".join(model_words))
    source_key = _loose_gurmukhi_key("".join(source_words))
    lcs_length = _lcs_length(list(model_key), list(source_key))
    model_coverage = lcs_length / len(model_key) if model_key else 0.0
    source_coverage = lcs_length / len(source_key) if source_key else 0.0
    f1 = (
        2 * lcs_length / (len(model_key) + len(source_key))
        if model_key or source_key
        else 1.0
    )
    return {
        "lcs_characters": lcs_length,
        "model_coverage": round(model_coverage, 4),
        "source_coverage": round(source_coverage, 4),
        "f1": round(f1, 4),
    }


def _lcs_length(left: list[str], right: list[str]) -> int:
    if len(left) > len(right):
        left, right = right, left
    previous = [0] * (len(left) + 1)
    for right_word in right:
        current = [0]
        for index, left_word in enumerate(left, 1):
            if left_word == right_word:
                current.append(previous[index - 1] + 1)
            else:
                current.append(max(previous[index], current[-1]))
        previous = current
    return previous[-1]


def _classify_window(
    *,
    model_result: dict[str, Any] | None,
    model_word_count: int,
    unresolved_share: float,
    raw_agreement: dict[str, float | int],
    canonical_agreement: dict[str, float | int],
    raw_loose_character_agreement: dict[str, float | int],
    canonical_loose_character_agreement: dict[str, float | int],
    sanitizer_shabad_id: str,
    model_shabad_id: str,
    model_corpus_decisive: bool,
) -> str:
    if not model_result or not model_result.get("ok"):
        return "model_failure"
    if (
        not model_result.get("has_intelligible_voice")
        or not model_result.get("heard_gurmukhi_words")
    ):
        return "no_intelligible_voice"
    if model_word_count < 3:
        return "model_text_too_short"

    raw_coverage = float(raw_loose_character_agreement["model_coverage"])
    canonical_coverage = float(canonical_loose_character_agreement["model_coverage"])
    corpus_conflict = bool(
        model_corpus_decisive
        and sanitizer_shabad_id
        and model_shabad_id
        and sanitizer_shabad_id != model_shabad_id
    )
    if canonical_coverage >= 0.75:
        return "sanitizer_agrees"
    if raw_coverage >= 0.80 and raw_coverage - canonical_coverage >= 0.20:
        if unresolved_share >= 0.50:
            return "sanitizer_abstains"
        if corpus_conflict and _source_prefix(sanitizer_shabad_id) != _source_prefix(model_shabad_id):
            return "candidate_conflict"
        return "sanitizer_underperforms_raw"
    if unresolved_share >= 0.50 and model_corpus_decisive:
        return "sanitizer_abstains"
    if corpus_conflict and canonical_coverage < 0.45:
        return "candidate_conflict"
    if canonical_coverage >= 0.55:
        return "partial_agreement"
    return "low_agreement"


def _build_summary(rows: list[dict[str, Any]]) -> dict[str, Any]:
    eligible = [row for row in rows if float(row["duration_seconds"]) >= 5.0]
    by_video: dict[str, Any] = {}
    for video_id in sorted({str(row["video_id"]) for row in eligible}):
        video_rows = [row for row in eligible if row["video_id"] == video_id]
        by_video[video_id] = _summarize_rows(video_rows)
    return {
        "window_count": len(rows),
        "eligible_window_count": len(eligible),
        "excluded_short_window_count": len(rows) - len(eligible),
        "overall": _summarize_rows(eligible),
        "by_video": by_video,
    }


def _summarize_rows(rows: list[dict[str, Any]]) -> dict[str, Any]:
    classifications = Counter(str(row["classification"]) for row in rows)
    model_ok = [row for row in rows if row["model_ok"]]
    voiced = [
        row
        for row in model_ok
        if row["model_has_intelligible_voice"] and row["model_word_count"]
    ]
    sanitizer_sources = Counter(
        _source_prefix(str(row["sanitizer_shabad_id"]))
        for row in rows
        if row["sanitizer_shabad_id"]
    )
    model_sources = Counter(
        _source_prefix(str(row["model_corpus_shabad_id"]))
        for row in voiced
        if row["model_corpus_shabad_id"]
    )
    conflict_source_pairs = Counter(
        (
            _source_prefix(str(row["sanitizer_shabad_id"])),
            _source_prefix(str(row["model_corpus_shabad_id"])),
        )
        for row in voiced
        if row["model_corpus_decisive"]
        and row["sanitizer_shabad_id"]
        and row["model_corpus_shabad_id"]
        and row["model_corpus_shabad_id"] != row["sanitizer_shabad_id"]
    )
    return {
        "window_count": len(rows),
        "classification_counts": dict(sorted(classifications.items())),
        "model_success_count": len(model_ok),
        "model_voiced_count": len(voiced),
        "mean_raw_model_coverage": _mean(
            float(row["raw_agreement"]["model_coverage"]) for row in voiced
        ),
        "mean_canonical_model_coverage": _mean(
            float(row["canonical_agreement"]["model_coverage"]) for row in voiced
        ),
        "mean_raw_loose_character_coverage": _mean(
            float(row["raw_loose_character_agreement"]["model_coverage"])
            for row in voiced
        ),
        "mean_canonical_loose_character_coverage": _mean(
            float(row["canonical_loose_character_agreement"]["model_coverage"])
            for row in voiced
        ),
        "strong_raw_agreement_count": sum(
            float(row["raw_agreement"]["model_coverage"]) >= 0.65
            for row in voiced
        ),
        "strong_canonical_agreement_count": sum(
            float(row["canonical_agreement"]["model_coverage"]) >= 0.65
            for row in voiced
        ),
        "strong_canonical_loose_agreement_count": sum(
            float(row["canonical_loose_character_agreement"]["model_coverage"])
            >= 0.75
            for row in voiced
        ),
        "unresolved_majority_count": sum(
            float(row["unresolved_share"]) >= 0.50 for row in rows
        ),
        "model_corpus_decisive_count": sum(
            bool(row["model_corpus_decisive"]) for row in voiced
        ),
        "candidate_agreement_count": sum(
            bool(row["model_corpus_decisive"])
            and bool(row["sanitizer_shabad_id"])
            and row["model_corpus_shabad_id"] == row["sanitizer_shabad_id"]
            for row in voiced
        ),
        "candidate_conflict_count": sum(
            bool(row["model_corpus_decisive"])
            and bool(row["sanitizer_shabad_id"])
            and bool(row["model_corpus_shabad_id"])
            and row["model_corpus_shabad_id"] != row["sanitizer_shabad_id"]
            for row in voiced
        ),
        "high_confidence_error_count": sum(
            row["classification"]
            in {"sanitizer_underperforms_raw", "candidate_conflict"}
            for row in rows
        ),
        "sanitizer_abstention_count": sum(
            row["classification"] == "sanitizer_abstains" for row in rows
        ),
        "corroborated_error_count": sum(
            row["classification"]
            in {"sanitizer_underperforms_raw", "candidate_conflict"}
            for row in rows
        ),
        "sanitizer_source_counts": dict(sorted(sanitizer_sources.items())),
        "model_corpus_source_counts": dict(sorted(model_sources.items())),
        "candidate_conflict_source_pairs": {
            f"{left}->{right}": count
            for (left, right), count in sorted(conflict_source_pairs.items())
        },
    }


def _source_prefix(identifier: str) -> str:
    return identifier.partition(":")[0] if identifier else ""


def _mean(values: Iterable[float]) -> float:
    collected = list(values)
    return round(sum(collected) / len(collected), 4) if collected else 0.0


def _read_jsonl(path: Path) -> list[dict[str, Any]]:
    return [
        json.loads(line)
        for line in path.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]


def _latest_by_id(
    rows: Iterable[dict[str, Any]],
    *,
    key: str,
) -> dict[str, dict[str, Any]]:
    return {str(row[key]): row for row in rows}


def _write_jsonl(path: Path, rows: Iterable[dict[str, Any]]) -> None:
    with path.open("w", encoding="utf-8") as output:
        for row in rows:
            output.write(
                json.dumps(row, ensure_ascii=False, separators=(",", ":")) + "\n"
            )


if __name__ == "__main__":
    raise SystemExit(main())
