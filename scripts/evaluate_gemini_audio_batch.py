#!/usr/bin/env python3
from __future__ import annotations

import argparse
import html
import json
import os
import random
from collections import Counter
from pathlib import Path
from typing import Any, Iterable

from evaluate_audio_sanitizer_calibration import (
    _build_summary,
    _evaluate_window,
    _latest_by_id,
    _read_jsonl,
)
from khoji.gurmukhi_units import (
    DEFAULT_GURMUKHI_UNITS_PATH,
    load_gurmukhi_unit_records,
)
from khoji.youtube_caption_teacher import _caption_shabad_vote_index


DEFAULT_RUN_DIR = Path(
    "data/phase1/gemini_audio_teacher/production_50h_20260706_12"
)
DEFAULT_SOURCE_ROOT = Path("data/phase1/youtube_caption_teacher")
CORROBORATED_CLASSIFICATIONS = {"sanitizer_agrees"}


def main() -> int:
    parser = argparse.ArgumentParser(
        description=(
            "Join blind Gemini Batch audio labels to raw captions and sanitizer "
            "output, then create residual and random-review manifests."
        )
    )
    parser.add_argument("--run-dir", type=Path, default=DEFAULT_RUN_DIR)
    parser.add_argument("--source-root", type=Path, default=DEFAULT_SOURCE_ROOT)
    parser.add_argument("--units", type=Path, default=DEFAULT_GURMUKHI_UNITS_PATH)
    parser.add_argument("--timing-padding-seconds", type=float, default=2.0)
    parser.add_argument("--review-sample-count", type=int, default=120)
    parser.add_argument("--review-low-confidence-share", type=float, default=0.8)
    parser.add_argument("--random-seed", type=int, default=20260716)
    args = parser.parse_args()

    if args.review_sample_count < 0:
        raise SystemExit("--review-sample-count cannot be negative")
    if not 0.0 <= args.review_low_confidence_share <= 1.0:
        raise SystemExit("--review-low-confidence-share must be between 0 and 1")

    windows = _read_jsonl(args.run_dir / "selected_windows.jsonl")
    results = _latest_by_id(
        _read_jsonl(args.run_dir / "batch_results.jsonl"),
        key="window_id",
    )
    video_ids = sorted({str(window["video_id"]) for window in windows})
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
    timing_padding_ms = round(args.timing_padding_seconds * 1000)
    rows = []
    for window in windows:
        video_id = str(window["video_id"])
        window_id = str(window["window_id"])
        row = _evaluate_window(
            window,
            results.get(window_id),
            source_data[video_id]["tokens"],
            source_data[video_id]["proposals"],
            vote_index=vote_index,
            timing_padding_ms=timing_padding_ms,
        )
        row["batch_result_present"] = window_id in results
        row["review_priority"] = _review_priority(row)
        rows.append(row)

    report_path = args.run_dir / "production_audit_report.jsonl"
    residual_path = args.run_dir / "remaining_low_confidence.jsonl"
    sample_path = args.run_dir / "random_review_sample.jsonl"
    summary_path = args.run_dir / "production_audit_summary.json"
    residual = sorted(
        (
            row
            for row in rows
            if row["classification"] not in CORROBORATED_CLASSIFICATIONS
        ),
        key=lambda row: (
            -int(row["review_priority"]),
            str(row["window_id"]),
        ),
    )
    sample = _review_sample(
        rows,
        sample_count=args.review_sample_count,
        low_confidence_share=args.review_low_confidence_share,
        random_seed=args.random_seed,
    )

    _write_jsonl(report_path, rows)
    _write_jsonl(residual_path, residual)
    _write_jsonl(sample_path, sample)

    final_rows = _build_final_label_rows(
        args.run_dir,
        selected_rows=rows,
        source_data=source_data,
        vote_index=vote_index,
        timing_padding_ms=timing_padding_ms,
    )
    final_manifest_path = args.run_dir / "final_label_manifest.jsonl"
    final_review_path = args.run_dir / "final_human_review.jsonl"
    final_sample_path = args.run_dir / "final_random_review_sample.jsonl"
    final_sample_html_path = args.run_dir / "final_random_review_sample.html"
    final_review = [
        row for row in final_rows if row["requires_human_review"]
    ]
    final_sample = _final_review_sample(
        final_rows,
        sample_count=args.review_sample_count,
        random_seed=args.random_seed,
    )
    _write_jsonl(final_manifest_path, final_rows)
    _write_jsonl(final_review_path, final_review)
    _write_jsonl(final_sample_path, final_sample)
    _write_review_html(final_sample_html_path, final_sample)

    summary = _build_summary(rows)
    summary.update(
        {
            "run_dir": str(args.run_dir),
            "selected_window_count": len(windows),
            "batch_result_count": len(results),
            "joined_batch_result_count": sum(
                bool(row["batch_result_present"]) for row in rows
            ),
            "remaining_low_confidence_count": len(residual),
            "review_priority_counts": dict(
                sorted(Counter(row["review_priority"] for row in rows).items())
            ),
            "random_review_sample_count": len(sample),
            "random_review_low_confidence_count": sum(
                row["classification"] not in CORROBORATED_CLASSIFICATIONS
                for row in sample
            ),
            "random_seed": args.random_seed,
            "report_path": str(report_path),
            "remaining_low_confidence_path": str(residual_path),
            "random_review_sample_path": str(sample_path),
            "final_label_decision_counts": dict(
                sorted(
                    Counter(row["label_decision"] for row in final_rows).items()
                )
            ),
            "final_label_decision_hours": _decision_hours(final_rows),
            "final_human_review_count": len(final_review),
            "final_label_manifest_path": str(final_manifest_path),
            "final_human_review_path": str(final_review_path),
            "final_random_review_sample_path": str(final_sample_path),
            "final_random_review_sample_html_path": str(final_sample_html_path),
        }
    )
    summary_path.write_text(
        json.dumps(summary, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0


def _review_priority(row: dict[str, Any]) -> int:
    classification = str(row["classification"])
    priorities = {
        "model_failure": 100,
        "candidate_conflict": 95,
        "low_agreement": 90,
        "sanitizer_underperforms_raw": 85,
        "sanitizer_unresolved_model_decisive": 80,
        "model_text_too_short": 75,
        "no_intelligible_voice": 70,
        "partial_agreement": 60,
        "sanitizer_agrees": 10,
    }
    priority = priorities.get(classification, 50)
    model_confidence = row.get("model_confidence")
    if isinstance(model_confidence, (int, float)) and model_confidence < 0.5:
        priority += 5
    return priority


def _review_sample(
    rows: list[dict[str, Any]],
    *,
    sample_count: int,
    low_confidence_share: float,
    random_seed: int,
) -> list[dict[str, Any]]:
    if not rows or sample_count == 0:
        return []
    rng = random.Random(random_seed)
    residual = [
        row
        for row in rows
        if row["classification"] not in CORROBORATED_CLASSIFICATIONS
    ]
    corroborated = [
        row
        for row in rows
        if row["classification"] in CORROBORATED_CLASSIFICATIONS
    ]
    rng.shuffle(residual)
    rng.shuffle(corroborated)

    target = min(sample_count, len(rows))
    residual_target = min(
        len(residual),
        round(target * low_confidence_share),
    )
    selected = residual[:residual_target]
    selected.extend(corroborated[: target - len(selected)])
    if len(selected) < target:
        selected.extend(residual[residual_target : residual_target + target - len(selected)])
    rng.shuffle(selected)
    return selected


def _build_final_label_rows(
    run_dir: Path,
    *,
    selected_rows: list[dict[str, Any]],
    source_data: dict[str, dict[str, list[dict[str, Any]]]],
    vote_index: Any,
    timing_padding_ms: int,
) -> list[dict[str, Any]]:
    all_windows_path = run_dir / "all_windows.jsonl"
    if not all_windows_path.exists():
        return [_add_label_decision(row, audio_judged=True) for row in selected_rows]

    selected_by_id = {
        str(row["window_id"]): row for row in selected_rows
    }
    final_rows = []
    for window in _read_jsonl(all_windows_path):
        window_id = str(window["window_id"])
        selected_row = selected_by_id.get(window_id)
        if selected_row is not None:
            final_rows.append(
                _add_label_decision(selected_row, audio_judged=True)
            )
            continue
        video_id = str(window["video_id"])
        unjudged_row = _evaluate_window(
            window,
            None,
            source_data[video_id]["tokens"],
            source_data[video_id]["proposals"],
            vote_index=vote_index,
            timing_padding_ms=timing_padding_ms,
        )
        final_rows.append(
            _add_label_decision(unjudged_row, audio_judged=False)
        )
    return final_rows


def _add_label_decision(
    row: dict[str, Any],
    *,
    audio_judged: bool,
) -> dict[str, Any]:
    decision = "human_review"
    label_source = ""
    label_words = ""
    confidence_tier = "review"
    reason = str(row["classification"])
    requires_human_review = True

    if not audio_judged:
        decision = "provisional_sanitizer"
        label_source = "canonical_sanitizer"
        label_words = str(row["canonical_sanitizer_words"])
        confidence_tier = "provisional_high"
        reason = "sanitizer_filter_did_not_route_window_to_audio_judge"
        requires_human_review = False
    elif (
        row["classification"] == "sanitizer_agrees"
        and float(row.get("model_confidence") or 0.0) >= 0.8
    ):
        decision = "goldish_canonical"
        label_source = "canonical_sanitizer"
        label_words = str(row["canonical_sanitizer_words"])
        confidence_tier = "goldish"
        reason = "blind_audio_model_corroborates_canonical_sanitizer"
        requires_human_review = False
    elif (
        row["classification"] == "sanitizer_underperforms_raw"
        and float(row.get("model_confidence") or 0.0) >= 0.8
        and float(row["raw_agreement"]["model_coverage"]) >= 0.65
        and float(row["raw_agreement"]["source_coverage"]) >= 0.65
    ):
        decision = "goldish_raw_caption"
        label_source = "raw_youtube_caption"
        label_words = str(row["raw_caption_words"])
        confidence_tier = "goldish"
        reason = "blind_audio_model_bidirectionally_corroborates_raw_caption"
        requires_human_review = False
    elif (
        row["classification"] == "no_intelligible_voice"
        and int(row["proposal_count"]) == 0
    ):
        decision = "abstain_no_voice"
        label_source = "none"
        confidence_tier = "abstain"
        reason = "audio_model_and_caption_pipeline_both_have_no_words"
        requires_human_review = False

    return {
        **row,
        "audio_judged": audio_judged,
        "label_decision": decision,
        "label_source": label_source,
        "label_words": label_words,
        "label_confidence_tier": confidence_tier,
        "label_decision_reason": reason,
        "requires_human_review": requires_human_review,
    }


def _decision_hours(rows: list[dict[str, Any]]) -> dict[str, float]:
    durations: Counter[str] = Counter()
    for row in rows:
        durations[str(row["label_decision"])] += float(row["duration_seconds"])
    return {
        decision: round(seconds / 3600, 4)
        for decision, seconds in sorted(durations.items())
    }


def _final_review_sample(
    rows: list[dict[str, Any]],
    *,
    sample_count: int,
    random_seed: int,
) -> list[dict[str, Any]]:
    if not rows or sample_count == 0:
        return []
    rng = random.Random(random_seed)
    review = [row for row in rows if row["requires_human_review"]]
    goldish = [
        row
        for row in rows
        if row["label_confidence_tier"] in {"goldish", "abstain"}
    ]
    provisional = [
        row
        for row in rows
        if row["label_confidence_tier"] == "provisional_high"
    ]
    for group in (review, goldish, provisional):
        rng.shuffle(group)

    target = min(sample_count, len(rows))
    review_target = min(len(review), round(target * 0.6))
    goldish_target = min(len(goldish), round(target * 0.2))
    selected = review[:review_target] + goldish[:goldish_target]
    selected.extend(provisional[: target - len(selected)])
    if len(selected) < target:
        selected_ids = {str(row["window_id"]) for row in selected}
        remaining = [
            row for row in rows if str(row["window_id"]) not in selected_ids
        ]
        rng.shuffle(remaining)
        selected.extend(remaining[: target - len(selected)])
    rng.shuffle(selected)
    return selected


def _write_jsonl(path: Path, rows: Iterable[dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as output:
        for row in rows:
            output.write(
                json.dumps(row, ensure_ascii=False, separators=(",", ":")) + "\n"
            )


def _write_review_html(path: Path, rows: list[dict[str, Any]]) -> None:
    decision_counts = Counter(str(row["label_decision"]) for row in rows)
    options = "\n".join(
        (
            f'<option value="{html.escape(decision)}">'
            f"{html.escape(decision)} ({count})</option>"
        )
        for decision, count in sorted(decision_counts.items())
    )
    table_rows = "\n".join(
        _review_html_row(path.parent, row) for row in rows
    )
    document = f"""<!doctype html>
<html lang="pa">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Khoji Audio Label Review</title>
<style>
:root {{
  color-scheme: light;
  font-family: -apple-system, BlinkMacSystemFont, "Noto Sans Gurmukhi", sans-serif;
  background: #f4f5f7;
  color: #202124;
}}
* {{ box-sizing: border-box; }}
body {{ margin: 0; }}
header {{
  position: sticky;
  top: 0;
  z-index: 2;
  display: grid;
  grid-template-columns: minmax(240px, 1fr) auto minmax(220px, 360px);
  gap: 12px;
  align-items: center;
  padding: 12px 16px;
  background: #ffffff;
  border-bottom: 1px solid #d8dbe2;
}}
h1 {{ margin: 0; font-size: 18px; font-weight: 650; }}
.count {{ color: #5f6368; font-size: 13px; }}
.filters {{ display: flex; gap: 8px; }}
select, input {{
  min-height: 36px;
  border: 1px solid #b7bbc4;
  border-radius: 6px;
  background: #ffffff;
  color: #202124;
  padding: 6px 9px;
  font: inherit;
}}
input {{ width: 100%; }}
main {{ overflow-x: auto; }}
table {{
  width: 100%;
  min-width: 1180px;
  border-collapse: collapse;
  table-layout: fixed;
  background: #ffffff;
}}
th, td {{
  padding: 10px;
  border-bottom: 1px solid #e1e3e8;
  border-right: 1px solid #eceef1;
  text-align: left;
  vertical-align: top;
  overflow-wrap: anywhere;
}}
th {{
  position: sticky;
  top: 61px;
  z-index: 1;
  background: #eef0f3;
  color: #45484f;
  font-size: 12px;
  text-transform: uppercase;
}}
td {{ font-size: 14px; line-height: 1.45; }}
tr[data-review="true"] {{ background: #fff7e8; }}
tr[data-tier="goldish"] {{ background: #edf8f0; }}
tr[data-tier="provisional_high"] {{ background: #eef5fb; }}
.meta {{ color: #5f6368; font-size: 12px; }}
.decision {{ font-weight: 650; }}
audio {{ width: 100%; min-width: 210px; height: 36px; }}
.audio-col {{ width: 250px; }}
.meta-col {{ width: 210px; }}
.text-col {{ width: 260px; }}
[hidden] {{ display: none !important; }}
@media (max-width: 760px) {{
  header {{
    position: static;
    grid-template-columns: 1fr;
  }}
  th {{ top: 0; }}
}}
</style>
</head>
<body>
<header>
  <div>
    <h1>Khoji Audio Label Review</h1>
    <div class="count">{len(rows)} stratified windows</div>
  </div>
  <div class="filters">
    <select id="decision-filter" aria-label="Decision filter">
      <option value="">All decisions</option>
      {options}
    </select>
  </div>
  <input id="search" type="search" aria-label="Search labels" placeholder="Search words or window ID">
</header>
<main>
<table>
  <thead>
    <tr>
      <th class="audio-col">Audio</th>
      <th class="meta-col">Window</th>
      <th class="text-col">Gemini audio</th>
      <th class="text-col">Raw caption</th>
      <th class="text-col">Sanitizer</th>
    </tr>
  </thead>
  <tbody>
    {table_rows}
  </tbody>
</table>
</main>
<script>
const decisionFilter = document.querySelector("#decision-filter");
const search = document.querySelector("#search");
const rows = [...document.querySelectorAll("tbody tr")];
function applyFilters() {{
  const decision = decisionFilter.value;
  const query = search.value.trim().toLocaleLowerCase();
  for (const row of rows) {{
    const decisionMatches = !decision || row.dataset.decision === decision;
    const queryMatches = !query || row.textContent.toLocaleLowerCase().includes(query);
    row.hidden = !(decisionMatches && queryMatches);
  }}
}}
decisionFilter.addEventListener("change", applyFilters);
search.addEventListener("input", applyFilters);
</script>
</body>
</html>
"""
    path.write_text(document, encoding="utf-8")


def _review_html_row(base_dir: Path, row: dict[str, Any]) -> str:
    clip_path = Path(str(row["clip_path"]))
    audio_path = os.path.relpath(clip_path, start=base_dir)
    decision = str(row["label_decision"])
    confidence_tier = str(row["label_confidence_tier"])
    requires_review = str(bool(row["requires_human_review"])).lower()
    meta = (
        f'<div class="decision">{html.escape(decision)}</div>'
        f'<div>{html.escape(str(row["window_id"]))}</div>'
        f'<div class="meta">{html.escape(str(row["classification"]))}</div>'
        f'<div class="meta">sanitizer {html.escape(str(row["sanitizer_shabad_id"]))}'
        f' / audio {html.escape(str(row["model_corpus_shabad_id"]))}</div>'
    )
    return (
        f'<tr data-decision="{html.escape(decision)}" '
        f'data-tier="{html.escape(confidence_tier)}" '
        f'data-review="{requires_review}">'
        f'<td><audio controls preload="none" src="{html.escape(audio_path)}"></audio></td>'
        f"<td>{meta}</td>"
        f'<td lang="pa">{html.escape(str(row["model_heard_gurmukhi_words"]))}</td>'
        f'<td lang="pa">{html.escape(str(row["raw_caption_words"]))}</td>'
        f'<td lang="pa">{html.escape(str(row["canonical_sanitizer_words"]))}</td>'
        "</tr>"
    )


if __name__ == "__main__":
    raise SystemExit(main())
