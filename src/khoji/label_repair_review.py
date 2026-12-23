"""Read immutable repair runs and append separate, explicitly human audit events."""
from __future__ import annotations

from datetime import UTC, datetime
import hashlib
import json
from pathlib import Path
import re
import threading
from urllib.parse import urlencode


REPO_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_REPAIR_ROOT = REPO_ROOT / "data/phase1/label_repairs"
_WRITE_LOCK = threading.Lock()


def _rows(path):
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def _run(root, run_id):
    root = root.resolve()
    runs = sorted(p.parent for p in root.glob("*/repair_summary.json")
                  if p.parent.resolve().parent == root)
    if not runs:
        raise ValueError("No label repair runs available")
    if not run_id:
        return runs[-1], runs
    for run in runs:
        if run.name == run_id:
            return run, runs
    raise ValueError("Unknown repair run")


def _load(run):
    summary = json.loads((run / "repair_summary.json").read_text(encoding="utf-8"))
    manifest = run / "repair_windows.jsonl"
    if hashlib.sha256(manifest.read_bytes()).hexdigest() != summary["repair_windows_sha256"]:
        raise ValueError("Repair manifest changed; regenerate rather than auditing stale proposals")
    return summary, _rows(manifest)


def review_state(root: Path = DEFAULT_REPAIR_ROOT, run_id: str = "") -> dict:
    run, runs = _run(root, run_id)
    summary, windows = _load(run)
    for row in windows:
        row["audio_url"] = "/api/repair-audio?" + urlencode({"run_id": run.name, "window_id": row["window_id"]})
    reviews_path = run / "human_audit.jsonl"
    latest = {}
    with _WRITE_LOCK:
        for review in _rows(reviews_path) if reviews_path.exists() else []:
            latest[review["segment_id"] or review["window_id"]] = review
    return {"ok": True, "run_id": run.name, "runs": [r.name for r in runs],
            "summary": summary, "windows": windows, "reviews": latest}


def audio_path(root: Path, run_id: str, window_id: str) -> Path:
    run, _ = _run(root, run_id)
    _, windows = _load(run)
    row = next((row for row in windows if row["window_id"] == window_id), None)
    if not row:
        raise ValueError("Unknown repair window")
    path = Path(row["clip_path"])
    path = (path if path.is_absolute() else REPO_ROOT / path).resolve()
    if not path.is_relative_to((REPO_ROOT / "data").resolve()) or not path.is_file():
        raise ValueError("Repair audio must be an existing file under repository data")
    if hashlib.sha256(path.read_bytes()).hexdigest() != row["audio_sha256"]:
        raise ValueError("Audio changed since repair")
    return path


def save_review(root: Path, payload: dict) -> dict:
    if not isinstance(payload, dict):
        raise ValueError("Expected audit object")
    run, _ = _run(root, str(payload.get("run_id", "")))
    summary, windows = _load(run)
    if payload.get("repair_windows_sha256") != summary["repair_windows_sha256"]:
        raise ValueError("Stale audit; reload the repair run")
    event_id = str(payload.get("event_id", ""))
    if not re.fullmatch(r"[a-zA-Z0-9_-]{8,80}", event_id):
        raise ValueError("Invalid audit event ID")
    window_id = str(payload.get("window_id", ""))
    window = next((r for r in windows if r["window_id"] == window_id), None)
    if window is None:
        raise ValueError("Unknown repair window")
    segment_id = str(payload.get("segment_id", ""))
    segment = next((s for s in window["segments"] if s["segment_id"] == segment_id), None)
    if segment_id and segment is None:
        raise ValueError("Unknown repair segment")
    decision = str(payload.get("decision", ""))
    allowed = {"line_correct", "line_wrong", "uncertain"} if segment else {"exclusion_correct", "missed_line", "uncertain"}
    if decision not in allowed:
        raise ValueError("Invalid audit decision")
    timing = str(payload.get("timing", "not_checked"))
    if timing not in {"not_checked", "correct", "too_early", "too_late", "crosses_line", "uncertain"}:
        raise ValueError("Invalid timing assessment")
    if decision != "line_correct" and timing == "correct":
        raise ValueError("Cannot confirm timing of an unconfirmed line")
    audio_kind = str(payload.get("audio_kind", "not_checked"))
    if audio_kind not in {"not_checked", "kirtan", "recitation", "speech", "instrumental", "uncertain"}:
        raise ValueError("Invalid audio kind")
    if decision == "line_correct" and segment["status"] not in {"proposed_line", "text_equivalent_ids"}:
        raise ValueError("Ambiguous or out-of-scope candidates cannot be accepted as SGGS labels")
    note = str(payload.get("note", ""))
    if len(note) > 2000:
        raise ValueError("Audit note is too long")
    if payload.get("listened") is not True:
        raise ValueError("Listening confirmation is required")
    event = {
        "event_id": event_id, "run_id": run.name, "window_id": window_id,
        "segment_id": segment_id, "decision": decision, "timing": timing, "note": note,
        "audio_kind": audio_kind,
        "listened": True, "reviewer_type": "human", "review_mode": "proposal_assisted",
        "repair_windows_sha256": summary["repair_windows_sha256"],
        "source_audio_sha256": window["audio_sha256"],
        "candidate_line_ids": segment["candidate_line_ids"] if segment else [],
        "created_at": datetime.now(UTC).isoformat(),
        "eligible_for_gold_eval": False,
    }
    path = run / "human_audit.jsonl"
    with _WRITE_LOCK:
        previous = _rows(path) if path.exists() else []
        duplicate = next((r for r in previous if r["event_id"] == event_id), None)
        if duplicate:
            if any(duplicate.get(k) != v for k, v in event.items() if k != "created_at"):
                raise ValueError("Audit event ID already used for different content")
            return {"ok": True, "review": duplicate}
        with path.open("a", encoding="utf-8") as output:
            output.write(json.dumps(event, ensure_ascii=False, separators=(",", ":")) + "\n")
    return {"ok": True, "review": event}
