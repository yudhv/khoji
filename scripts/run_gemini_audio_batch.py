#!/usr/bin/env python3
from __future__ import annotations

import argparse
import base64
import json
import os
import subprocess
import time
import urllib.error
import urllib.request
from collections import Counter
from pathlib import Path
from typing import Any, Iterable


DEFAULT_MODEL = "gemini-3.1-flash-lite"
DEFAULT_SOURCE_ROOT = Path("data/phase1/youtube_caption_teacher")
DEFAULT_OUTPUT_ROOT = Path("data/phase1/gemini_audio_teacher")
DEFAULT_RUN_NAME = "production_50h_20260706_12"
TERMINAL_STATES = {
    "JOB_STATE_SUCCEEDED",
    "JOB_STATE_FAILED",
    "JOB_STATE_CANCELLED",
    "JOB_STATE_EXPIRED",
    "BATCH_STATE_SUCCEEDED",
    "BATCH_STATE_FAILED",
    "BATCH_STATE_CANCELLED",
    "BATCH_STATE_EXPIRED",
}
PROMPT = """Use only the attached audio. Do not use captions, metadata, files, code, corpus lookup, or candidate identifiers.

Transcribe every Punjabi or Gurbani word actually audible in this clip in Gurmukhi only, never Latin transliteration or Devanagari. Preserve the heard word order and repetitions. Do not complete a phrase beyond the audio and do not replace uncertain words with a remembered Gurbani line. If there is no intelligible Punjabi or Gurbani speech or singing, return an empty string.
Do not repeat a word or phrase more times than it is heard. If the repetition count is uncertain, stop rather than extrapolate.

Return strict JSON only:
{
  "heard_gurmukhi_words": "...",
  "confidence": 0.0,
  "has_intelligible_voice": true,
  "notes": "brief uncertainty note"
}
"""
RESPONSE_SCHEMA = {
    "type": "OBJECT",
    "properties": {
        "heard_gurmukhi_words": {"type": "STRING"},
        "confidence": {"type": "NUMBER"},
        "has_intelligible_voice": {"type": "BOOLEAN"},
        "notes": {"type": "STRING"},
    },
    "required": [
        "heard_gurmukhi_words",
        "confidence",
        "has_intelligible_voice",
        "notes",
    ],
}


def main() -> int:
    parser = argparse.ArgumentParser(
        description=(
            "Prepare low-confidence caption windows and run blind audio labeling "
            "through the Gemini Batch API."
        )
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    prepare = subparsers.add_parser("prepare")
    _add_common_paths(prepare)
    prepare.add_argument("--video-id", action="append", required=True)
    prepare.add_argument("--window-seconds", type=int, default=30)
    prepare.add_argument("--timing-padding-seconds", type=float, default=2.0)
    prepare.add_argument("--unresolved-share", type=float, default=0.15)
    prepare.add_argument("--review-only-share", type=float, default=0.15)
    prepare.add_argument("--mixed-candidate-ratio", type=float, default=0.15)

    submit = subparsers.add_parser("submit")
    _add_common_paths(submit)
    submit.add_argument("--model", default=DEFAULT_MODEL)
    submit.add_argument("--requests-per-job", type=int, default=80)
    submit.add_argument("--max-jobs", type=int)
    submit.add_argument("--canary-count", type=int, default=0)
    submit.add_argument(
        "--failed-only",
        action="store_true",
        help="Retry only failed results after the initial Batch run completes.",
    )

    poll = subparsers.add_parser("poll")
    _add_common_paths(poll)
    poll.add_argument("--wait", action="store_true")
    poll.add_argument("--poll-seconds", type=int, default=30)

    args = parser.parse_args()
    if args.command == "prepare":
        return _prepare(args)
    if args.command == "submit":
        return _submit(args)
    return _poll(args)


def _add_common_paths(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--source-root", type=Path, default=DEFAULT_SOURCE_ROOT)
    parser.add_argument("--output-root", type=Path, default=DEFAULT_OUTPUT_ROOT)
    parser.add_argument("--run-name", default=DEFAULT_RUN_NAME)


def _prepare(args: argparse.Namespace) -> int:
    if args.window_seconds <= 0:
        raise SystemExit("--window-seconds must be positive")
    run_dir = args.output_root / args.run_name
    clip_root = run_dir / "clips"
    run_dir.mkdir(parents=True, exist_ok=True)

    all_rows: list[dict[str, Any]] = []
    selected_rows: list[dict[str, Any]] = []
    all_window_count = 0
    total_duration = 0.0
    selected_duration = 0.0
    selection_reasons: Counter[str] = Counter()
    by_video: dict[str, Any] = {}

    for video_id in args.video_id:
        source_dir = args.source_root / video_id
        audio_path = _find_audio_path(source_dir)
        proposals = _read_jsonl(
            source_dir / "canonical_alignment_proposals.jsonl"
        )
        duration = _probe_duration(audio_path)
        clips = _segment_audio(
            audio_path,
            clip_root / video_id,
            window_seconds=args.window_seconds,
        )
        video_selected = 0
        video_selected_duration = 0.0
        for index, clip_path in enumerate(clips):
            start_seconds = index * args.window_seconds
            end_seconds = min(duration, start_seconds + args.window_seconds)
            duration_seconds = max(0.0, end_seconds - start_seconds)
            if duration_seconds <= 0:
                continue
            window = _score_window(
                video_id=video_id,
                start_seconds=start_seconds,
                end_seconds=end_seconds,
                clip_path=clip_path,
                proposals=proposals,
                timing_padding_seconds=args.timing_padding_seconds,
                unresolved_threshold=args.unresolved_share,
                review_only_threshold=args.review_only_share,
                mixed_candidate_threshold=args.mixed_candidate_ratio,
            )
            all_rows.append(window)
            all_window_count += 1
            total_duration += duration_seconds
            if not window["selected"]:
                continue
            selected_rows.append(window)
            selected_duration += duration_seconds
            video_selected += 1
            video_selected_duration += duration_seconds
            selection_reasons.update(window["selection_reasons"])
        by_video[video_id] = {
            "duration_seconds": round(duration, 3),
            "window_count": len(clips),
            "selected_window_count": video_selected,
            "selected_duration_seconds": round(video_selected_duration, 3),
        }

    all_path = run_dir / "all_windows.jsonl"
    selected_path = run_dir / "selected_windows.jsonl"
    _write_jsonl(all_path, all_rows)
    _write_jsonl(selected_path, selected_rows)
    summary = {
        "run_name": args.run_name,
        "video_ids": args.video_id,
        "window_seconds": args.window_seconds,
        "timing_padding_seconds": args.timing_padding_seconds,
        "thresholds": {
            "unresolved_share": args.unresolved_share,
            "review_only_share": args.review_only_share,
            "mixed_candidate_ratio": args.mixed_candidate_ratio,
        },
        "window_count": all_window_count,
        "selected_window_count": len(selected_rows),
        "selected_window_share": round(
            len(selected_rows) / all_window_count if all_window_count else 0.0,
            4,
        ),
        "total_audio_hours": round(total_duration / 3600, 4),
        "selected_audio_hours": round(selected_duration / 3600, 4),
        "selection_reason_counts": dict(sorted(selection_reasons.items())),
        "by_video": by_video,
        "all_windows_path": str(all_path),
        "selected_windows_path": str(selected_path),
    }
    (run_dir / "prepare_summary.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0


def _score_window(
    *,
    video_id: str,
    start_seconds: float,
    end_seconds: float,
    clip_path: Path,
    proposals: list[dict[str, Any]],
    timing_padding_seconds: float,
    unresolved_threshold: float,
    review_only_threshold: float,
    mixed_candidate_threshold: float,
) -> dict[str, Any]:
    start_ms = round((start_seconds - timing_padding_seconds) * 1000)
    end_ms = round((end_seconds + timing_padding_seconds) * 1000)
    window_proposals = [
        proposal
        for proposal in proposals
        if int(proposal.get("token_start_ms", 0)) < end_ms
        and int(proposal.get("token_end_ms", 0)) > start_ms
    ]
    tiers = Counter(
        str(proposal.get("review_tier") or "unresolved")
        for proposal in window_proposals
    )
    candidates = Counter(
        str(proposal.get("candidate_shabad_id"))
        for proposal in window_proposals
        if proposal.get("candidate_shabad_id")
    )
    proposal_count = len(window_proposals)
    denominator = max(1, proposal_count)
    unresolved_share = tiers["unresolved"] / denominator
    review_only_share = tiers["review_only"] / denominator
    training_safe_share = tiers["training_safe"] / denominator
    ranked_candidates = candidates.most_common()
    mixed_candidate_ratio = (
        ranked_candidates[1][1] / ranked_candidates[0][1]
        if len(ranked_candidates) > 1 and ranked_candidates[0][1]
        else 0.0
    )

    reasons = []
    if proposal_count == 0:
        reasons.append("no_caption_proposals")
    if unresolved_share >= unresolved_threshold:
        reasons.append("unresolved_share")
    if review_only_share >= review_only_threshold:
        reasons.append("review_only_share")
    if mixed_candidate_ratio >= mixed_candidate_threshold:
        reasons.append("mixed_candidates")

    return {
        "window_id": f"{video_id}:{start_seconds:08.3f}-{end_seconds:08.3f}",
        "video_id": video_id,
        "start_seconds": round(start_seconds, 3),
        "end_seconds": round(end_seconds, 3),
        "duration_seconds": round(end_seconds - start_seconds, 3),
        "clip_path": str(clip_path),
        "selected": bool(reasons),
        "selection_reasons": reasons,
        "proposal_count": proposal_count,
        "review_tier_counts": dict(sorted(tiers.items())),
        "unresolved_share": round(unresolved_share, 4),
        "review_only_share": round(review_only_share, 4),
        "training_safe_share": round(training_safe_share, 4),
        "mixed_candidate_ratio": round(mixed_candidate_ratio, 4),
        "candidate_counts": dict(ranked_candidates[:5]),
    }


def _submit(args: argparse.Namespace) -> int:
    if args.requests_per_job <= 0:
        raise SystemExit("--requests-per-job must be positive")
    api_key = os.environ.get("GEMINI_API_KEY")
    if not api_key:
        raise SystemExit("GEMINI_API_KEY is not set")

    run_dir = args.output_root / args.run_name
    selected = _read_jsonl(run_dir / "selected_windows.jsonl")
    if args.failed_only:
        _aggregate_results(run_dir)
        failed_ids = {
            str(row["window_id"])
            for row in _read_jsonl(run_dir / "batch_results.jsonl")
            if _needs_retry(row)
        }
        selected = [
            row for row in selected if str(row["window_id"]) in failed_ids
        ]
    jobs_path = run_dir / "batch_jobs.jsonl"
    submitted_ids = {
        str(row["chunk_id"])
        for row in _read_jsonl_if_exists(jobs_path)
        if row.get("job_name")
    }
    if args.failed_only:
        chunks = _retry_chunks(
            selected,
            requests_per_job=args.requests_per_job,
        )
    else:
        chunks = _submission_chunks(
            selected,
            requests_per_job=args.requests_per_job,
            canary_count=args.canary_count,
        )
    pending = [chunk for chunk in chunks if chunk["chunk_id"] not in submitted_ids]
    if args.max_jobs is not None:
        pending = pending[: args.max_jobs]

    print(
        json.dumps(
            {
                "run_name": args.run_name,
                "model": args.model,
                "selected_window_count": len(selected),
                "chunk_count": len(chunks),
                "submitted_chunk_count": len(submitted_ids),
                "pending_chunk_count": len(pending),
                "canary_count": args.canary_count,
                "failed_only": args.failed_only,
            }
        ),
        flush=True,
    )
    for chunk in pending:
        requests = [
            _batch_request(row, model=args.model)
            for row in chunk["windows"]
        ]
        payload = {
            "batch": {
                "display_name": chunk["display_name"],
                "input_config": {"requests": {"requests": requests}},
            }
        }
        payload_bytes = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        if len(payload_bytes) >= 20_000_000:
            raise RuntimeError(
                f"{chunk['chunk_id']} payload is {len(payload_bytes)} bytes; "
                "reduce --requests-per-job"
            )
        response = _json_request(
            (
                "https://generativelanguage.googleapis.com/v1beta/models/"
                f"{args.model}:batchGenerateContent"
            ),
            api_key=api_key,
            payload=payload,
            method="POST",
        )
        job_name = str(response.get("name") or "")
        if not job_name:
            raise RuntimeError(
                f"Batch creation did not return a job name: {response}"
            )
        job_row = {
            "chunk_id": chunk["chunk_id"],
            "display_name": chunk["display_name"],
            "job_name": job_name,
            "model": args.model,
            "request_count": len(requests),
            "request_keys": [str(row["window_id"]) for row in chunk["windows"]],
            "payload_bytes": len(payload_bytes),
            "created_response": response,
        }
        _append_jsonl(jobs_path, job_row)
        print(
            json.dumps(
                {
                    "chunk_id": chunk["chunk_id"],
                    "job_name": job_name,
                    "request_count": len(requests),
                    "payload_bytes": len(payload_bytes),
                }
            ),
            flush=True,
        )
    return 0


def _submission_chunks(
    selected: list[dict[str, Any]],
    *,
    requests_per_job: int,
    canary_count: int,
) -> list[dict[str, Any]]:
    if canary_count:
        windows = selected[:canary_count]
        return [
            {
                "chunk_id": f"canary_{canary_count:03d}",
                "display_name": f"khoji-audio-canary-{canary_count}",
                "windows": windows,
            }
        ]

    by_video: dict[str, list[dict[str, Any]]] = {}
    for row in selected:
        by_video.setdefault(str(row["video_id"]), []).append(row)
    chunks = []
    for video_id, rows in by_video.items():
        for index in range(0, len(rows), requests_per_job):
            chunk_index = index // requests_per_job
            chunks.append(
                {
                    "chunk_id": f"{video_id}_{chunk_index:03d}",
                    "display_name": f"khoji-audio-{video_id}-{chunk_index:03d}",
                    "windows": rows[index : index + requests_per_job],
                }
            )
    return chunks


def _retry_chunks(
    selected: list[dict[str, Any]],
    *,
    requests_per_job: int,
) -> list[dict[str, Any]]:
    return [
        {
            "chunk_id": f"zz_retry_{index // requests_per_job:03d}",
            "display_name": f"khoji-audio-retry-{index // requests_per_job:03d}",
            "windows": selected[index : index + requests_per_job],
        }
        for index in range(0, len(selected), requests_per_job)
    ]


def _needs_retry(row: dict[str, Any]) -> bool:
    if not row.get("ok"):
        return True
    heard_words = str(row.get("heard_gurmukhi_words") or "")
    return bool(heard_words) and not any(
        "\u0a00" <= character <= "\u0a7f" for character in heard_words
    )


def _batch_request(window: dict[str, Any], *, model: str) -> dict[str, Any]:
    del model
    clip_path = Path(str(window["clip_path"]))
    audio_b64 = base64.b64encode(clip_path.read_bytes()).decode("ascii")
    return {
        "request": {
            "contents": [
                {
                    "role": "user",
                    "parts": [
                        {"text": PROMPT},
                        {
                            "inline_data": {
                                "mime_type": "audio/mpeg",
                                "data": audio_b64,
                            }
                        },
                    ],
                }
            ],
            "generation_config": {
                "response_mime_type": "application/json",
                "response_schema": RESPONSE_SCHEMA,
                "temperature": 0,
                "max_output_tokens": 512,
            },
        },
        "metadata": {"key": str(window["window_id"])},
    }


def _poll(args: argparse.Namespace) -> int:
    api_key = os.environ.get("GEMINI_API_KEY")
    if not api_key:
        raise SystemExit("GEMINI_API_KEY is not set")
    if args.poll_seconds <= 0:
        raise SystemExit("--poll-seconds must be positive")
    run_dir = args.output_root / args.run_name
    jobs = _read_jsonl(run_dir / "batch_jobs.jsonl")
    if not jobs:
        raise SystemExit("No submitted jobs found")

    while True:
        states = _poll_once(run_dir, jobs, api_key=api_key)
        unfinished = sum(state not in TERMINAL_STATES for state in states.values())
        print(
            json.dumps(
                {
                    "job_count": len(jobs),
                    "state_counts": dict(sorted(Counter(states.values()).items())),
                    "unfinished_job_count": unfinished,
                }
            ),
            flush=True,
        )
        if not args.wait or unfinished == 0:
            break
        time.sleep(args.poll_seconds)
    _aggregate_results(run_dir)
    return 0


def _poll_once(
    run_dir: Path,
    jobs: list[dict[str, Any]],
    *,
    api_key: str,
) -> dict[str, str]:
    status_dir = run_dir / "batch_status"
    result_dir = run_dir / "batch_results"
    status_dir.mkdir(parents=True, exist_ok=True)
    result_dir.mkdir(parents=True, exist_ok=True)
    states = {}
    for job in jobs:
        chunk_id = str(job["chunk_id"])
        job_name = str(job["job_name"])
        result_path = result_dir / f"{chunk_id}.jsonl"
        if result_path.exists():
            states[chunk_id] = "BATCH_STATE_SUCCEEDED"
            continue
        response = _json_request(
            f"https://generativelanguage.googleapis.com/v1beta/{job_name}",
            api_key=api_key,
            method="GET",
        )
        (status_dir / f"{chunk_id}.json").write_text(
            json.dumps(response, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
        state = _job_state(response)
        states[chunk_id] = state
        if state in {"JOB_STATE_SUCCEEDED", "BATCH_STATE_SUCCEEDED"}:
            _write_job_results(
                result_path,
                response,
                request_keys=[str(key) for key in job["request_keys"]],
                chunk_id=chunk_id,
                job_name=job_name,
            )
    return states


def _job_state(response: dict[str, Any]) -> str:
    return str(
        response.get("state")
        or (response.get("metadata") or {}).get("state")
        or ("JOB_STATE_SUCCEEDED" if response.get("done") else "JOB_STATE_PENDING")
    )


def _write_job_results(
    path: Path,
    job_response: dict[str, Any],
    *,
    request_keys: list[str],
    chunk_id: str,
    job_name: str,
) -> None:
    destination = job_response.get("dest") or job_response.get("response") or {}
    inline_responses = (
        destination.get("inlinedResponses")
        or destination.get("inlined_responses")
        or []
    )
    if isinstance(inline_responses, dict):
        inline_responses = (
            inline_responses.get("inlinedResponses")
            or inline_responses.get("inlined_responses")
            or []
        )
    if not isinstance(inline_responses, list):
        raise RuntimeError(
            f"Unexpected inline Batch response shape for {chunk_id}: "
            f"{type(inline_responses).__name__}"
        )
    rows = []
    for index, inline_response in enumerate(inline_responses):
        metadata = inline_response.get("metadata") or {}
        window_id = str(
            metadata.get("key")
            or (
                request_keys[index]
                if index < len(request_keys)
                else f"{chunk_id}:{index}"
            )
        )
        response = inline_response.get("response") or {}
        error = inline_response.get("error")
        parsed = _parse_batch_response(response)
        rows.append(
            {
                "window_id": window_id,
                "chunk_id": chunk_id,
                "job_name": job_name,
                "ok": not error and parsed.get("ok", False),
                "error": error or parsed.get("error", ""),
                **{key: value for key, value in parsed.items() if key != "ok"},
            }
        )
    _write_jsonl(path, rows)


def _parse_batch_response(response: dict[str, Any]) -> dict[str, Any]:
    candidates = response.get("candidates") or []
    if not candidates:
        return {"ok": False, "error": "Batch response had no candidates"}
    candidate = candidates[0]
    parts = candidate.get("content", {}).get("parts", [])
    text = "".join(
        str(part.get("text") or "")
        for part in parts
        if not part.get("thought")
    )
    try:
        parsed = json.loads(text)
    except json.JSONDecodeError as exc:
        return {
            "ok": False,
            "error": str(exc),
            "raw_response_text": text,
            "finish_reason": candidate.get("finishReason"),
            "usage": response.get("usageMetadata", {}),
        }
    return {
        "ok": True,
        "heard_gurmukhi_words": str(
            parsed.get("heard_gurmukhi_words") or ""
        ).strip(),
        "confidence": parsed.get("confidence"),
        "has_intelligible_voice": parsed.get("has_intelligible_voice"),
        "notes": str(parsed.get("notes") or ""),
        "finish_reason": candidate.get("finishReason"),
        "usage": response.get("usageMetadata", {}),
    }


def _aggregate_results(run_dir: Path) -> None:
    rows = []
    for path in sorted((run_dir / "batch_results").glob("*.jsonl")):
        rows.extend(_read_jsonl(path))
    latest = {str(row["window_id"]): row for row in rows}
    output_rows = [latest[key] for key in sorted(latest)]
    _write_jsonl(run_dir / "batch_results.jsonl", output_rows)
    summary = {
        "result_count": len(output_rows),
        "successful_count": sum(bool(row.get("ok")) for row in output_rows),
        "failed_count": sum(not row.get("ok") for row in output_rows),
        "results_path": str(run_dir / "batch_results.jsonl"),
    }
    (run_dir / "batch_results_summary.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )


def _segment_audio(
    audio_path: Path,
    clip_dir: Path,
    *,
    window_seconds: int,
) -> list[Path]:
    duration = _probe_duration(audio_path)
    expected_count = max(
        1,
        int((duration + window_seconds - 0.001) // window_seconds),
    )
    clip_dir.mkdir(parents=True, exist_ok=True)
    existing = sorted(clip_dir.glob("clip_*.mp3"))
    if len(existing) == expected_count:
        return existing
    for path in existing:
        path.unlink()
    subprocess.run(
        [
            "ffmpeg",
            "-v",
            "error",
            "-y",
            "-i",
            str(audio_path),
            "-vn",
            "-ac",
            "1",
            "-ar",
            "16000",
            "-b:a",
            "32k",
            "-f",
            "segment",
            "-segment_time",
            str(window_seconds),
            "-reset_timestamps",
            "1",
            str(clip_dir / "clip_%06d.mp3"),
        ],
        check=True,
    )
    clips = sorted(clip_dir.glob("clip_*.mp3"))
    if len(clips) != expected_count:
        raise RuntimeError(
            f"Expected {expected_count} clips for {audio_path}, found {len(clips)}"
        )
    return clips


def _find_audio_path(directory: Path) -> Path:
    candidates = sorted(
        path
        for path in directory.glob("audio.*")
        if path.is_file()
        and path.suffix not in {".json", ".json3", ".part", ".ytdl"}
    )
    if not candidates:
        raise FileNotFoundError(f"No audio file found under {directory}")
    return candidates[0]


def _probe_duration(audio_path: Path) -> float:
    result = subprocess.run(
        [
            "ffprobe",
            "-v",
            "error",
            "-show_entries",
            "format=duration",
            "-of",
            "default=noprint_wrappers=1:nokey=1",
            str(audio_path),
        ],
        check=True,
        capture_output=True,
        text=True,
    )
    return float(result.stdout.strip())


def _json_request(
    url: str,
    *,
    api_key: str,
    method: str,
    payload: dict[str, Any] | None = None,
) -> dict[str, Any]:
    data = json.dumps(payload).encode("utf-8") if payload is not None else None
    request = urllib.request.Request(
        url,
        data=data,
        headers={
            "content-type": "application/json",
            "x-goog-api-key": api_key,
        },
        method=method,
    )
    try:
        with urllib.request.urlopen(request, timeout=300) as response:
            parsed = json.load(response)
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", "replace")
        raise RuntimeError(f"Gemini HTTP {exc.code}: {detail[:4000]}") from exc
    if not isinstance(parsed, dict):
        raise RuntimeError(f"Gemini returned a non-object response: {parsed}")
    return parsed


def _read_jsonl(path: Path) -> list[dict[str, Any]]:
    return [
        json.loads(line)
        for line in path.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]


def _read_jsonl_if_exists(path: Path) -> list[dict[str, Any]]:
    return _read_jsonl(path) if path.exists() else []


def _write_jsonl(path: Path, rows: Iterable[dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as output:
        for row in rows:
            output.write(
                json.dumps(row, ensure_ascii=False, separators=(",", ":")) + "\n"
            )


def _append_jsonl(path: Path, row: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as output:
        output.write(
            json.dumps(row, ensure_ascii=False, separators=(",", ":")) + "\n"
        )


if __name__ == "__main__":
    raise SystemExit(main())
