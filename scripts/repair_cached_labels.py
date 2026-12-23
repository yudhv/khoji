#!/usr/bin/env python3
"""Build a versioned, audit-ready pilot from cached Gemini results. No API calls."""
from __future__ import annotations

import argparse
from collections import Counter
import json
from pathlib import Path
import subprocess
import time

from audit_youtube_teacher_pool import digest, read_rows, write_jsonl
from khoji.label_repair import PhraseIndex, REPAIR_VERSION, repair_window
from khoji.gurmukhi_units import tokenize_word_units
from khoji.youtube_caption_teacher import parse_json3_caption_tokens, split_caption_words


REPO = Path(__file__).resolve().parents[1]
POOL = REPO / "data/phase1/gemini_audio_teacher/production_50h_20260706_12"
AUDIT = REPO / "data/phase1/youtube_quality_audit/20261009/pool_audit"


def iter_jsonl(path):
    with path.open(encoding="utf-8") as source:
        for line in source:
            if line.strip():
                yield json.loads(line)


def caption_tokens(path, video_id):
    tokens = parse_json3_caption_tokens(path, video_id=video_id, language="pa-orig")
    events = json.loads(path.read_text(encoding="utf-8"))["events"]
    result = []
    for token in tokens:
        segment = events[token.event_index]["segs"][token.segment_index]
        result.append({**token.to_dict(),
                       "interpolated": len(split_caption_words(segment.get("utf8", ""))) > 1})
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--packets", type=Path, default=AUDIT / "review_packets.jsonl")
    parser.add_argument("--pool", type=Path, default=POOL)
    parser.add_argument("--source-root", type=Path, default=REPO / "data/phase1/youtube_caption_teacher")
    parser.add_argument("--units", type=Path, default=REPO / "data/derived/all_canonical_gurmukhi_units.jsonl")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if args.output.exists():
        parser.error("Use a new output directory; prior repair runs are immutable")
    started = time.monotonic()
    packets = read_rows(args.packets)
    if not packets or len({p["window_id"] for p in packets}) != len(packets):
        parser.error("Expected nonempty, unique sampled windows")
    inputs = [args.packets, args.pool / "final_label_manifest.jsonl",
              args.pool / "batch_results.jsonl", args.pool / "batch_jobs.jsonl", args.units]
    # Protect historical labels/reviews as well as the raw evidence. They are not
    # inputs to retrieval and cannot silently become machine-written corrections.
    inputs.extend(sorted((REPO / "data/phase1/recordings").glob("*.jsonl")))
    inputs.extend(sorted((REPO / "data/phase1/recordings").glob("*.tsv")))
    inputs.extend([Path(__file__), REPO / "src/khoji/label_repair.py",
                   REPO / "src/khoji/gurmukhi_units.py",
                   REPO / "src/khoji/youtube_caption_teacher.py"])
    baseline = {str(path.resolve()): digest(path) for path in inputs}
    rows = read_rows(args.pool / "final_label_manifest.jsonl")
    by_id = {row["window_id"]: row for row in rows}
    if len(by_id) != len(rows):
        parser.error("Duplicate source manifest IDs")
    results = {row["window_id"]: row for row in read_rows(args.pool / "batch_results.jsonl")}
    jobs = {row["chunk_id"]: row for row in read_rows(args.pool / "batch_jobs.jsonl")}
    for row in rows:
        result = results.get(row["window_id"])
        if result:
            if tokenize_word_units(result.get("heard_gurmukhi_words") or "") != tokenize_word_units(row.get("model_heard_gurmukhi_words") or ""):
                raise ValueError(f"Cached transcript differs from manifest: {row['window_id']}")
            row.update(model_ok=bool(result.get("ok")),
                       model_has_intelligible_voice=bool(result.get("has_intelligible_voice")),
                       audio_judged=True)
        elif row.get("audio_judged"):
            raise ValueError(f"Missing raw teacher result: {row['window_id']}")
    print("Indexing canonical Gurmukhi, including out-of-scope diagnostic sources...", flush=True)
    index = PhraseIndex(iter_jsonl(args.units))
    if not any(not line.shabad_id.startswith("SGGS:") for line in index.lines.values()):
        parser.error("Diagnostic corpus must include non-SGGS sources to detect source conflicts")
    sources = {}
    for video_id in sorted({p["video_id"] for p in packets}):
        path = args.source_root / video_id / "captions.pa-orig.json3"
        baseline[str(path.resolve())] = digest(path)
        sources[video_id] = caption_tokens(path, video_id)
    repaired = []
    for packet in packets:
        row = by_id[packet["window_id"]]
        for key in ("video_id", "start_seconds", "end_seconds", "clip_path"):
            if packet[key] != row[key]:
                raise ValueError(f"Packet/source mismatch: {packet['window_id']} {key}")
        clip = Path(packet["clip_path"])
        clip = clip if clip.is_absolute() else REPO / clip
        if not clip.is_file() or digest(clip) != packet["audio_sha256"]:
            raise ValueError(f"Missing/changed audio: {clip}")
        baseline[str(clip.resolve())] = packet["audio_sha256"]
        probe = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration",
                                "-of", "default=noprint_wrappers=1:nokey=1", str(clip)],
                               capture_output=True, text=True, check=True)
        duration = float(probe.stdout.strip())
        if abs(duration - (packet["end_seconds"] - packet["start_seconds"])) > 0.25:
            raise ValueError(f"Unexpected clip duration: {clip} {duration}")
        nearby = [neighbor for neighbor in rows if neighbor["video_id"] == row["video_id"]
                  and neighbor["window_id"] != row["window_id"]
                  and abs(neighbor["start_seconds"] - row["start_seconds"]) <= 90]
        result = repair_window(packet, row, sources[row["video_id"]], index, neighbors=nearby)
        result["clip_path"] = str(clip.resolve())
        result["decoded_duration_seconds"] = duration
        raw = results.get(row["window_id"], {})
        job = jobs.get(raw.get("chunk_id"), {})
        result["teacher_provenance"] = {
            "model": job.get("model"), "job_name": raw.get("job_name"),
            "chunk_id": raw.get("chunk_id"), "new_audio_call": False,
            "raw_results_sha256": baseline[str((args.pool / "batch_results.jsonl").resolve())],
            "model_revision": "not_recorded_in_legacy_output",
            "original_transcript_gurmukhi": raw.get("heard_gurmukhi_words", ""),
        }
        repaired.append(result)
    segments = [segment for row in repaired for segment in row["segments"]]
    proposed = [s for s in segments if s["status"] in {"proposed_line", "text_equivalent_ids"}]
    # This queue is an output, never a billable job. A later pass may prioritize
    # disagreements; the present pilot never reads credentials or calls a model.
    followup = [{"window_id": r["window_id"], "clip_path": r["clip_path"],
                 "preferred_teacher_family": "gemini", "reasons": r["reasons"],
                 "submitted": False} for r in repaired if r["status"] == "quarantined"]
    changed = [path for path, old in baseline.items() if digest(path) != old]
    if changed:
        raise ValueError(f"Source files changed during repair: {changed}")
    summary = {
        "repair_version": REPAIR_VERSION, "window_count": len(repaired),
        "canonical_lines": len(index.lines), "sggs_lines": sum(
            line.shabad_id.startswith("SGGS:") for line in index.lines.values()),
        "window_statuses": dict(Counter(r["status"] for r in repaired)),
        "segment_statuses": dict(Counter(s["status"] for s in segments)),
        "proposed_segments": len(proposed),
        "changed_assignment_segments": sum(s["assignment_changed"] for s in proposed),
        "proposed_caption_seconds": round(sum(r["proposed_caption_seconds"] for r in repaired), 3),
        "unique_proposed_lines": len({i for s in proposed for i in s["candidate_line_ids"]}),
        "unique_proposed_shabads": len({c["shabad_id"] for s in proposed for c in s["candidates"]}),
        "assignment_comparison": dict(Counter(
            "unchanged" if set(s["candidate_line_ids"]) == set(s["previous_line_ids"]) else
            "new_candidate_no_old_id" if not s["previous_line_ids"] else
            "replaced_disjoint_candidates" if not set(s["candidate_line_ids"]) & set(s["previous_line_ids"]) else
            "narrowed_candidates" if set(s["candidate_line_ids"]) < set(s["previous_line_ids"]) else
            "expanded_or_changed_candidate_set" for s in proposed)),
        "quarantine_reasons": dict(Counter(reason for r in repaired for reason in r["reasons"])),
        "new_api_calls": 0, "training_labels_exported": 0, "gold_labels_created": 0,
        "source_files_unchanged": True, "source_sha256": baseline,
        "elapsed_seconds": round(time.monotonic() - started, 2),
        "limits": ["Candidate repairs, not acoustically verified labels or an accuracy estimate",
                   "Timing remains caption-derived; no new alignment model was run",
                   "Conservative phrase intersection omits unsupported words and uncertain audio",
                   "Kirtan versus recitation/speech remains unverified",
                   "Balanced 60-window triage sample is not population-representative",
                   "Other canonical sources are diagnostics only, not SGGS training labels"],
    }
    args.output.mkdir(parents=True)
    write_jsonl(args.output / "repair_windows.jsonl", repaired)
    write_jsonl(args.output / "proposed_line_segments.jsonl", proposed)
    write_jsonl(args.output / "gemini_followup_queue.jsonl", followup)
    summary["repair_windows_sha256"] = digest(args.output / "repair_windows.jsonl")
    (args.output / "repair_summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n")
    print(json.dumps({k: v for k, v in summary.items() if k != "source_sha256"}, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
