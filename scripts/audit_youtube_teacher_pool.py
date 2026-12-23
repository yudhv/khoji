#!/usr/bin/env python3
"""Audit cached teacher evidence without promoting labels or calling any API."""
from __future__ import annotations

import argparse
from bisect import bisect_left, bisect_right
from collections import Counter, defaultdict
import hashlib
import json
import math
from pathlib import Path
import random


DEFAULT_MANIFEST = Path(
    "data/phase1/gemini_audio_teacher/production_50h_20260706_12/final_label_manifest.jsonl"
)


def read_rows(path):
    with Path(path).open(encoding="utf-8") as source:
        return [json.loads(line) for line in source if line.strip()]


def digest(path):
    value = hashlib.sha256()
    with Path(path).open("rb") as source:
        for chunk in iter(lambda: source.read(1024 * 1024), b""):
            value.update(chunk)
    return value.hexdigest()


def interval(row):
    start = float(row["start_seconds"])
    end = float(row["end_seconds"])
    if not math.isfinite(start) or not math.isfinite(end) or start < 0 or end <= start:
        raise ValueError(f"Invalid interval: {row.get('window_id', '')}")
    return start, end


class ProposalIndex:
    def __init__(self, rows):
        self.rows = sorted(rows, key=lambda row: int(row["token_start_ms"]))
        self.starts = [int(row["token_start_ms"]) for row in self.rows]
        self.prefix_ends = []
        for row in self.rows:
            self.prefix_ends.append(max(
                int(row["token_end_ms"]),
                self.prefix_ends[-1] if self.prefix_ends else 0,
            ))

    def overlapping(self, start, end):
        # Prefix maxima retain long proposals that begin before a nearer token.
        left = bisect_right(self.prefix_ends, start * 1000)
        right = bisect_left(self.starts, end * 1000)
        return [row for row in self.rows[left:right]
                if int(row["token_end_ms"]) > start * 1000]


def audit_window(row, proposals, targets):
    start, end = interval(row)
    reasons = []
    if not row.get("audio_judged"):
        reasons.append("no_independent_audio_teacher")
    elif not row.get("model_ok"):
        reasons.append("audio_teacher_failed")
    elif not row.get("model_has_intelligible_voice"):
        reasons.append("audio_teacher_reports_no_words")
    if row.get("label_decision") == "goldish_raw_caption":
        reasons.append("raw_words_are_not_verified_canonical_line_ids")
    if (row.get("model_corpus_decisive") and row.get("sanitizer_shabad_id")
            and row.get("model_corpus_shabad_id")
            and row["model_corpus_shabad_id"] != row["sanitizer_shabad_id"]):
        reasons.append("decisive_shabad_conflict")
    candidate_ids = sorted({p["candidate_line_id"] for p in proposals
                            if p.get("candidate_line_id")})
    if not candidate_ids:
        reasons.append("no_canonical_line_candidate")
    elif len(candidate_ids) > 1:
        reasons.append("multiple_line_candidates_require_segmentation")
    if any(line_id not in targets for line_id in candidate_ids):
        reasons.append("candidate_outside_sggs_index")
    if any(p.get("review_tier") != "training_safe" for p in proposals):
        reasons.append("unresolved_or_review_only_proposals")
    agreement = row.get("canonical_agreement") or {}
    if not (float(agreement.get("model_coverage") or 0) >= 0.8
            and float(agreement.get("source_coverage") or 0) >= 0.8):
        reasons.append("insufficient_bidirectional_word_agreement")
    if not Path(row.get("clip_path") or "").is_file():
        reasons.append("audio_file_missing")
    return {
        "window_id": row["window_id"], "video_id": row["video_id"],
        "start_seconds": start, "end_seconds": end,
        "duration_seconds": end - start,
        "clip_path": row.get("clip_path", ""),
        "legacy_decision": row.get("label_decision", "missing"),
        "candidate_line_ids": candidate_ids,
        "audio_judged": bool(row.get("audio_judged")),
        "reasons": reasons,
        "audit_route": "resolve_evidence" if reasons else "verify_line_and_timing",
        "label_tier": "machine_evidence_unverified",
        "eligible_for_training": False,
        "eligible_for_gold_eval": False,
    }


def unique_duration(rows):
    by_video = defaultdict(list)
    for row in rows:
        by_video[row["video_id"]].append(interval(row))
    total = 0.0
    for spans in by_video.values():
        stop = 0.0
        for start, end in sorted(spans):
            total += max(0.0, end - max(start, stop))
            stop = max(stop, end)
    return total


def sample_windows(rows, per_stratum, seed):
    groups = defaultdict(list)
    for row in rows:
        groups[(row["video_id"], row["legacy_decision"])].append(row)
    rng = random.Random(seed)
    selected = []
    for key in sorted(groups):
        candidates = sorted(groups[key], key=lambda row: row["window_id"])
        rng.shuffle(candidates)
        for row in candidates[:per_stratum]:
            selected.append({**row, "stratum_size": len(candidates),
                             "stratum_sample_size": min(per_stratum, len(candidates))})
    return selected


def write_jsonl(path, rows):
    with path.open("w", encoding="utf-8") as output:
        for row in rows:
            output.write(json.dumps(row, ensure_ascii=False, separators=(",", ":")) + "\n")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest", type=Path, default=DEFAULT_MANIFEST)
    parser.add_argument("--source-root", type=Path, default=Path("data/phase1/youtube_caption_teacher"))
    parser.add_argument("--units", type=Path, default=Path("data/derived/sggs_gurmukhi_units.jsonl"))
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--per-stratum", type=int, default=2)
    parser.add_argument("--seed", type=int, default=20261009)
    args = parser.parse_args()
    if args.per_stratum < 1:
        parser.error("--per-stratum must be positive")
    if args.output.exists():
        parser.error("Use a new output directory to preserve previous audit evidence")

    rows = read_rows(args.manifest)
    if len({row["window_id"] for row in rows}) != len(rows):
        raise ValueError("Duplicate window IDs; resolve retries before auditing")
    targets = {row["line_id"]: row for row in read_rows(args.units)}
    sources, fingerprints, metadata = {}, {}, {}
    for video_id in sorted({row["video_id"] for row in rows}):
        directory = args.source_root / video_id
        proposal_path = directory / "canonical_alignment_proposals.jsonl"
        info_path = directory / "video_info.json"
        caption_paths = sorted(directory.glob("captions.pa*.json3"))
        sources[video_id] = ProposalIndex(read_rows(proposal_path))
        for path in [proposal_path, info_path, *caption_paths]:
            fingerprints[str(path)] = digest(path)
        info = json.loads(info_path.read_text(encoding="utf-8"))
        metadata[video_id] = {
            "title": info.get("title"), "upload_date": info.get("upload_date"),
            "duration_seconds": info.get("duration"), "channel_id": info.get("channel_id"),
            "manual_caption_languages": sorted(set(info.get("subtitles", {})) - {"live_chat"}),
            "punjabi_auto_caption_languages": sorted(
                set(info.get("automatic_captions", {})) & {"pa", "pa-orig"}),
        }

    audited = [audit_window(row, sources[row["video_id"]].overlapping(*interval(row)), targets)
               for row in rows]
    samples = sample_windows(audited, args.per_stratum, args.seed)
    original = {row["window_id"]: row for row in rows}
    packets = []
    for sample in samples:
        row = original[sample["window_id"]]
        proposals = sources[row["video_id"]].overlapping(*interval(row))
        canonical = [{"line_id": line_id, "shabad_id": targets[line_id]["shabad_id"],
                      "gurmukhi": targets[line_id]["normalized_gurmukhi"]}
                     for line_id in sample["candidate_line_ids"] if line_id in targets]
        packets.append({
            **sample,
            "audio_sha256": digest(row["clip_path"]) if Path(row["clip_path"]).is_file() else None,
            "raw_caption_gurmukhi": row.get("raw_caption_words", ""),
            "prior_blind_audio_teacher_gurmukhi": row.get("model_heard_gurmukhi_words", ""),
            "prior_sanitized_gurmukhi": row.get("canonical_sanitizer_words", ""),
            "canonical_candidates": canonical,
            "current_proposals": proposals,
            "review_instruction": (
                "Text-only review can flag contradictions but cannot verify audible words or timing. "
                "For independent audio review, hide this packet until the blind observation is saved. "
                "Do not repair a transcript by completing an unobserved canonical line."
            ),
        })
    by_decision = {}
    for decision in sorted({row["legacy_decision"] for row in audited}):
        group = [row for row in audited if row["legacy_decision"] == decision]
        by_decision[decision] = {
            "windows": len(group), "union_hours": round(unique_duration(group) / 3600, 4),
            "reasons": dict(sorted(Counter(reason for row in group for reason in row["reasons"]).items())),
        }
    inventory = {
        "purpose": "Evidence audit and review preparation only; no new ground-truth labels",
        "source_manifest": str(args.manifest), "source_manifest_sha256": digest(args.manifest),
        "canonical_sha256": digest(args.units), "input_sha256": fingerprints,
        "current_proposals_may_differ_from_legacy_teacher_inputs": True,
        "thresholds": {"bidirectional_word_coverage": 0.8},
        "sources": metadata, "window_count": len(audited),
        "summed_window_hours": round(sum(row["duration_seconds"] for row in audited) / 3600, 4),
        "union_window_hours": round(unique_duration(audited) / 3600, 4),
        "legacy_decisions": by_decision,
        "audit_routes": dict(Counter(row["audit_route"] for row in audited)),
        "review_sample_count": len(packets), "sample_seed": args.seed,
        "sample_method": "Uniform without replacement within video x legacy decision; not a population accuracy estimate",
        "training_exports_created": 0, "gold_labels_created": 0,
    }
    args.output.mkdir(parents=True)
    write_jsonl(args.output / "audit_windows.jsonl", audited)
    write_jsonl(args.output / "review_packets.jsonl", packets)
    (args.output / "inventory.json").write_text(
        json.dumps(inventory, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"output": str(args.output), "windows": len(audited),
                      "hours": inventory["union_window_hours"], "sample": len(packets),
                      "audit_routes": inventory["audit_routes"]}, indent=2))


if __name__ == "__main__":
    main()
