"""Append-only corrections over immutable repair evidence, never automatic gold labels."""
from __future__ import annotations

from copy import deepcopy
from datetime import UTC, datetime
import fcntl
import hashlib
import json
import math
import os
import re
import threading

from .label_repair_review import _load, _run, audio_path

_LOCK = threading.Lock()
OUTSIDE_SOURCES = {"ardaas", "dasam_granth", "bhai_gurdas_vaaran", "other"}
ASSIGNMENTS = {"line", "outside_sggs", "unclear_audio", "waheguru_chant", "uncertain", "unassigned"}


def event_changes(event):
    return event.get("changes") or [{k: event.get(k) for k in
        ("segment_id", "before", "after", "previous_event_id", "negative_line_ids")}]


def _latest(events):
    latest = {}
    for event in events:
        for change in event_changes(event):
            latest.setdefault(event["window_id"], {})[change["segment_id"]] = {
                **{k: v for k, v in event.items() if k != "changes"}, **change}
    return latest


class CorrectionConflict(ValueError):
    pass


def canonical_line(record):
    return {"line_id": record.line_id, "shabad_id": record.shabad_id,
            "line_order": record.line_order, "gurmukhi": record.gurmukhi,
            "normalized_gurmukhi": record.normalized_gurmukhi, "word_ranges": []}


def canonical_shabad(index, shabad_id):
    records = index.records_for_shabad(shabad_id)
    if not shabad_id.startswith("SGGS:") or not records:
        raise ValueError("Unknown SGGS shabad")
    return [canonical_line(r) for r in records]


def _history(run):
    path = run / "human_corrections.jsonl"
    if not path.exists():
        return []
    with path.open(encoding="utf-8") as source:
        fcntl.flock(source, fcntl.LOCK_SH)
        return [json.loads(line) for line in source if line.strip()]


def correction_state(root, run_id, index):
    run, _ = _run(root, run_id)
    summary, _ = _load(run)
    history = _history(run)
    if any(e["repair_windows_sha256"] != summary["repair_windows_sha256"] for e in history):
        raise ValueError("Correction history belongs to different source evidence")
    latest = _latest(history)
    shabads = {}
    for targets in latest.values():
        for event in targets.values():
            for candidate in (event["after"] or {}).get("candidates", []):
                sid = candidate["shabad_id"]
                if sid.startswith("SGGS:") and sid not in shabads:
                    shabads[sid] = canonical_shabad(index, sid)
    return {"corrections": latest, "correction_history": history, "correction_shabads": shabads}


def _duration(window):
    return min(window["end_seconds"] - window["start_seconds"],
               window.get("decoded_duration_seconds") or float("inf"))


def _original(segment):
    if segment is None:
        return None
    return {"assignment": "line" if segment.get("candidates") else "uncertain",
            "candidates": deepcopy(segment.get("candidates", [])),
            "start_seconds": segment["relative_start_seconds"],
            "end_seconds": segment["relative_end_seconds"],
            "timing_verified": False, "audio_kind": "not_checked",
            "provenance": "machine_proposal", "source_status": segment["status"]}


def _after(payload, window, index):
    assignment = payload.get("assignment")
    if not isinstance(assignment, str) or assignment not in ASSIGNMENTS:
        raise ValueError("Choose a canonical line or a supported audio category")
    outside_source = payload.get("outside_source", "")
    if not isinstance(outside_source, str):
        raise ValueError("Outside-SGGS source must be a category name")
    if assignment == "outside_sggs":
        if outside_source not in OUTSIDE_SOURCES:
            raise ValueError("Choose an outside-SGGS source")
    elif outside_source:
        raise ValueError("Outside-SGGS source requires an outside-SGGS assignment")
    start, end = payload.get("start_seconds"), payload.get("end_seconds")
    if any(isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v)
           for v in (start, end)) or not 0 <= start < end <= _duration(window):
        raise ValueError("Interval must fit inside this audio clip, with start before end")
    line_id = payload.get("line_id", "")
    candidates = []
    if assignment == "line":
        record = index.by_line_id.get(str(line_id))
        if record is None or not record.line_id.startswith("SGGS:"):
            raise ValueError("Select a line from the SGGS canonical corpus")
        candidates = [canonical_line(record)]
    elif line_id:
        raise ValueError("An unassigned interval cannot have a canonical line")
    timing = payload.get("timing_verified", False)
    if type(timing) is not bool or (timing and assignment in {"uncertain", "unclear_audio"}):
        raise ValueError("Cannot verify uncertain timing")
    kind = payload.get("audio_kind", "not_checked")
    if not isinstance(kind, str) or kind not in {"not_checked", "kirtan", "recitation", "speech", "instrumental", "uncertain"}:
        raise ValueError("Invalid audio kind")
    return {"assignment": assignment, "outside_source": outside_source,
            "chant_text": "ਵਾਹਿਗੁਰੂ" if assignment == "waheguru_chant" else "",
            "candidates": candidates,
            "start_seconds": start, "end_seconds": end, "timing_verified": timing,
            "audio_kind": kind, "provenance": "human_correction"}


def save_correction(root, payload, index, corpus_sha256):
    if not isinstance(payload, dict):
        raise ValueError("Expected correction object")
    run, _ = _run(root, str(payload.get("run_id", "")))
    summary, windows = _load(run)
    if payload.get("repair_windows_sha256") != summary["repair_windows_sha256"]:
        raise CorrectionConflict("Source evidence changed. Reload before editing.")
    event_id = str(payload.get("event_id", ""))
    if not re.fullmatch(r"[a-zA-Z0-9_-]{8,80}", event_id):
        raise ValueError("Invalid correction event ID")
    window = next((w for w in windows if w["window_id"] == payload.get("window_id")), None)
    if window is None:
        raise ValueError("Unknown repair window")
    segment_id = str(payload.get("segment_id", ""))
    segment = next((s for s in window["segments"] if s["segment_id"] == segment_id), None)
    if segment is None and not re.fullmatch(r"manual:[a-zA-Z0-9_-]{8,80}", segment_id):
        raise ValueError("Unknown repair interval")
    action = payload.get("action", "correct")
    if not isinstance(action, str) or action not in {"correct", "undo", "split", "merge"}:
        raise ValueError("Invalid correction action")
    note = payload.get("note", "")
    if not isinstance(note, str) or len(note) > 2000:
        raise ValueError("Note must be at most 2000 characters")
    if action != "undo" and payload.get("listened") is not True:
        raise ValueError("Confirm listening before saving a correction")
    if "expected_revision" not in payload:
        raise CorrectionConflict("Missing revision. Reload before editing.")
    # Check the actual bytes, not just the stored path or the browser's claim.
    audio_path(root, run.name, window["window_id"])
    request_hash = hashlib.sha256(json.dumps(payload, sort_keys=True, allow_nan=False).encode()).hexdigest()
    path = run / "human_corrections.jsonl"
    with _LOCK, path.open("a+", encoding="utf-8") as output:
        fcntl.flock(output, fcntl.LOCK_EX)
        output.seek(0)
        events = [json.loads(line) for line in output if line.strip()]
        duplicate = next((e for e in events if e["event_id"] == event_id), None)
        if duplicate:
            if duplicate["request_sha256"] != request_hash:
                raise CorrectionConflict("Event ID already used for different content")
            return {"ok": True, "correction": duplicate}
        if any(e["repair_windows_sha256"] != summary["repair_windows_sha256"] for e in events):
            raise CorrectionConflict("Correction history belongs to different source evidence")
        heads = _latest(events).get(window["window_id"], {})
        previous = heads.get(segment_id)
        revision = previous["event_id"] if previous else None
        if payload["expected_revision"] != revision:
            raise CorrectionConflict("This interval was edited elsewhere. Reload before saving.")
        window_revision = next((e["event_id"] for e in reversed(events) if e["window_id"] == window["window_id"]), None)
        if "expected_window_revision" in payload and payload["expected_window_revision"] != window_revision:
            raise CorrectionConflict("This window was edited elsewhere. Reload before saving.")
        before = previous["after"] if previous else _original(segment)
        negatives = payload.get("negative_line_ids", [])
        if not isinstance(negatives, list) or any(not isinstance(v, str) for v in negatives):
            raise ValueError("Invalid rejected line IDs")
        negatives = sorted(set(negatives))
        if action == "undo":
            if not previous or previous["action"] == "undo":
                raise ValueError("No latest correction to undo")
            if negatives:
                raise ValueError("Undo cannot create negative examples")
            after = previous["before"]
        elif action == "correct":
            after = _after(payload, window, index)
            old_ids = {c["line_id"] for c in (before or {}).get("candidates", [])}
            if not set(negatives) <= old_ids or (negatives and after["assignment"] != "line"):
                raise ValueError("Only explicitly rejected previous lines can form a contrastive pair")
            chosen = after["candidates"][0] if after["candidates"] else None
            for line_id in negatives:
                record = index.by_line_id.get(line_id)
                if not record or not line_id.startswith("SGGS:"):
                    raise ValueError("Rejected line must belong to SGGS")
                if record.normalized_gurmukhi == chosen["normalized_gurmukhi"]:
                    raise ValueError("Identical canonical text cannot be a negative example")
        else:
            if negatives:
                raise ValueError("Split and merge do not inherit negative examples")
            after = None
        changes = [{"segment_id": segment_id, "before": before, "after": after,
                    "previous_event_id": revision, "negative_line_ids": negatives}]
        effective = {s["segment_id"]: _original(s) for s in window["segments"]}
        effective.update({sid: e["after"] for sid, e in heads.items()})

        def change(sid, value):
            return {"segment_id": sid, "before": effective.get(sid), "after": value,
                    "previous_event_id": heads.get(sid, {}).get("event_id"), "negative_line_ids": []}

        if action == "undo":
            original_event = next(e for e in events if e["event_id"] == revision)
            if segment_id != original_event["segment_id"]:
                raise ValueError("Undo the complete operation from its history entry")
            changes = []
            for item in event_changes(original_event):
                sid = item["segment_id"]
                if heads.get(sid, {}).get("event_id") != revision:
                    raise CorrectionConflict("A related interval was edited after this operation; cannot undo it")
                changes.append(change(sid, item["before"]))
        elif action == "split":
            parts = payload.get("parts")
            if not isinstance(parts, list) or len(parts) != 2 or not all(isinstance(p, dict) for p in parts):
                raise ValueError("Split requires exactly two labeled parts")
            values = [_after(p, window, index) for p in parts]
            if abs(values[0]["end_seconds"] - values[1]["start_seconds"]) > .000001:
                raise ValueError("Split parts must share one boundary without a gap or overlap")
            new_id = f"manual:{event_id}"
            if new_id == segment_id or new_id in effective:
                raise ValueError("Split child ID already exists")
            changes = [change(segment_id, values[0]), change(new_id, values[1])]
        elif action == "merge":
            other_id = payload.get("merge_segment_id")
            other = effective.get(other_id) if isinstance(other_id, str) else None
            if not before or not other or other_id == segment_id:
                raise ValueError("Select two existing intervals to merge")
            identity = lambda value: (value["assignment"], value.get("outside_source", ""),
                                      sorted(c["line_id"] for c in value["candidates"]))
            if identity(before) != identity(other):
                raise ValueError("Only intervals with the same label can merge; correct their labels first")
            values = sorted([before, other], key=lambda v: v["start_seconds"])
            start, end = values[0]["start_seconds"], max(v["end_seconds"] for v in values)
            if any(v and sid not in {segment_id, other_id} and start < v["end_seconds"] and end > v["start_seconds"]
                   for sid, v in effective.items()):
                raise ValueError("Merge only neighboring intervals without intervening labels")
            if values[1]["start_seconds"] > values[0]["end_seconds"] + .001 and payload.get("confirm_gap") is not True:
                raise ValueError("Listen to and confirm the gap before merging across it")
            candidate_ids = [c["line_id"] for c in before["candidates"]]
            if before["assignment"] == "line" and len(candidate_ids) != 1:
                raise ValueError("Resolve ambiguous line IDs before merging")
            after = _after({**payload, "assignment": before["assignment"],
                            "outside_source": before.get("outside_source", ""),
                            "line_id": candidate_ids[0] if candidate_ids else "",
                            "start_seconds": start, "end_seconds": end}, window, index)
            changes = [change(segment_id, after), change(other_id, None)]

        # Replacing intersecting annotations is explicit and part of the same log event.
        if action != "undo":
            replacements = payload.get("replace_segment_ids", [])
            if not isinstance(replacements, list) or any(not isinstance(s, str) for s in replacements):
                raise ValueError("Invalid replacement interval IDs")
            touched = {c["segment_id"] for c in changes}
            spans = [c["after"] for c in changes if c["after"]]
            start = min(v["start_seconds"] for v in spans)
            end = max(v["end_seconds"] for v in spans)
            overlaps = {sid for sid, value in effective.items() if value and sid not in touched
                        and start < value["end_seconds"] and end > value["start_seconds"]}
            if set(replacements) != overlaps:
                raise ValueError("Overlapping labels need explicit replacement confirmation; reload if they changed")
            for sid in sorted(overlaps):
                value = effective[sid]
                if value["start_seconds"] < start or value["end_seconds"] > end:
                    raise ValueError("Replacement would remove audio outside this span; split or extend first")
                changes.append(change(sid, None))
            if (action in {"split", "merge"} or replacements) and "expected_window_revision" not in payload:
                raise CorrectionConflict("Missing window revision for a timeline operation")
        primary = changes[0]
        before, after = primary["before"], primary["after"]
        event = {
            "schema_version": 2, "event_id": event_id, "request_sha256": request_hash,
            "run_id": run.name, "window_id": window["window_id"], "video_id": window["video_id"],
            "segment_id": segment_id, "action": action, "previous_event_id": revision,
            "undo_of_event_id": revision if action == "undo" else None,
            "before": before, "after": after, "source_segment": segment,
            "negative_line_ids": negatives, "note": note,
            "listened": action != "undo", "reviewer_type": "human",
            "review_mode": "proposal_assisted", "created_at": datetime.now(UTC).isoformat(),
            "repair_windows_sha256": summary["repair_windows_sha256"],
            "source_audio_sha256": window["audio_sha256"], "canonical_corpus_sha256": corpus_sha256,
            "window_start_seconds": window["start_seconds"],
            "eligible_for_training": False, "eligible_for_gold_eval": False,
        }
        if len(changes) > 1:
            event["changes"] = changes
        output.write(json.dumps(event, ensure_ascii=False, separators=(",", ":")) + "\n")
        output.flush()
        os.fsync(output.fileno())
    return {"ok": True, "correction": event}


def correction_examples(root, run_id, index):
    """Export only current human corrections; rejected IDs require explicit evidence."""
    state = correction_state(root, run_id, index)
    examples, category_examples = [], []
    for targets in state["corrections"].values():
        for event in targets.values():
            after = event["after"]
            if event["action"] == "undo" or not after:
                continue
            example = {
                "event_id": event["event_id"], "run_id": event["run_id"],
                "window_id": event["window_id"], "video_id": event["video_id"],
                "segment_id": event["segment_id"], "source_audio_sha256": event["source_audio_sha256"],
                "repair_windows_sha256": event["repair_windows_sha256"],
                "canonical_corpus_sha256": event["canonical_corpus_sha256"],
                "start_seconds": after["start_seconds"], "end_seconds": after["end_seconds"],
                "recording_start_seconds": event["window_start_seconds"] + after["start_seconds"],
                "recording_end_seconds": event["window_start_seconds"] + after["end_seconds"],
                "positive": after["candidates"][0] if after["assignment"] == "line" else None,
                "assignment": after["assignment"], "outside_source": after.get("outside_source", ""),
                "chant_text": after.get("chant_text", ""),
                "negative_line_ids": event["negative_line_ids"],
                "timing_verified": after["timing_verified"], "audio_kind": after["audio_kind"],
                "review_mode": "proposal_assisted", "label_granularity": "line_identity_not_word_alignment",
                "eligible_for_training": False, "eligible_for_gold_eval": False,
                "requires": ["training_admission_review", "recording_disjoint_split", "overlap_contradiction_review",
                             *([] if after["timing_verified"] else ["timing_review"]),
                             *([] if after["audio_kind"] == "kirtan" else ["kirtan_scope_review"])],
            }
            if after["assignment"] == "line":
                examples.append(example)
            else:
                example["requires"].append("category_admission_review")
                example["use_as_sggs_negative"] = False
                category_examples.append(example)
    return {"ok": True, "examples": examples, "category_examples": category_examples,
            "policy": "Candidates only; unclear audio is never an automatic negative"}
