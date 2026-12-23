from __future__ import annotations

import argparse
import base64
import json
import os
import subprocess
import threading
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from typing import Any


DEFAULT_MODEL = "gemini-3.1-flash-lite"
DEFAULT_SOURCE_ROOT = Path("data/phase1/youtube_caption_teacher")
DEFAULT_OUTPUT_ROOT = Path("data/phase1/gemini_audio_teacher")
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
        description="Blindly transcribe fixed audio windows with the standard Gemini API."
    )
    parser.add_argument("--video-id", action="append", required=True)
    parser.add_argument("--source-root", type=Path, default=DEFAULT_SOURCE_ROOT)
    parser.add_argument("--output-root", type=Path, default=DEFAULT_OUTPUT_ROOT)
    parser.add_argument("--run-name", required=True)
    parser.add_argument("--model", default=DEFAULT_MODEL)
    parser.add_argument("--window-seconds", type=int, default=30)
    parser.add_argument("--workers", type=int, default=6)
    parser.add_argument("--limit", type=int)
    parser.add_argument("--prepare-only", action="store_true")
    args = parser.parse_args()

    if args.window_seconds <= 0:
        raise SystemExit("--window-seconds must be positive")
    if args.workers <= 0:
        raise SystemExit("--workers must be positive")

    run_dir = args.output_root / args.run_name
    run_dir.mkdir(parents=True, exist_ok=True)
    manifest_path = run_dir / "windows.jsonl"
    result_path = run_dir / "standard_results.jsonl"
    summary_path = run_dir / "summary.json"

    windows = _prepare_windows(
        video_ids=args.video_id,
        source_root=args.source_root,
        run_dir=run_dir,
        window_seconds=args.window_seconds,
    )
    _write_jsonl(manifest_path, windows)
    if args.limit is not None:
        windows = windows[: args.limit]

    if args.prepare_only:
        print(f"Prepared {len(windows)} windows under {run_dir}")
        return 0

    api_key = os.environ.get("GEMINI_API_KEY")
    if not api_key:
        raise SystemExit("GEMINI_API_KEY is not set")

    completed = _load_completed_results(result_path)
    pending = [window for window in windows if window["window_id"] not in completed]
    print(
        json.dumps(
            {
                "run_name": args.run_name,
                "model": args.model,
                "window_count": len(windows),
                "completed_count": len(completed),
                "pending_count": len(pending),
            }
        ),
        flush=True,
    )

    write_lock = threading.Lock()
    started_at = time.time()
    failures = 0
    with ThreadPoolExecutor(max_workers=args.workers) as executor:
        futures = {
            executor.submit(_label_window, window, args.model, api_key): window
            for window in pending
        }
        for future in as_completed(futures):
            window = futures[future]
            try:
                result = future.result()
            except Exception as exc:  # noqa: BLE001 - retain failed call evidence.
                result = {
                    **window,
                    "model": args.model,
                    "ok": False,
                    "error_type": type(exc).__name__,
                    "error": str(exc),
                }
            if not result.get("ok"):
                failures += 1
            with write_lock:
                with result_path.open("a", encoding="utf-8") as output:
                    output.write(
                        json.dumps(result, ensure_ascii=False, separators=(",", ":"))
                    )
                    output.write("\n")
            print(
                json.dumps(
                    {
                        "window_id": result["window_id"],
                        "ok": result.get("ok", False),
                        "confidence": result.get("confidence"),
                        "elapsed_seconds": result.get("elapsed_seconds"),
                        "error": result.get("error", ""),
                    },
                    ensure_ascii=False,
                ),
                flush=True,
            )

    final_results = _load_latest_results(result_path)
    selected_results = [
        final_results[window["window_id"]]
        for window in windows
        if window["window_id"] in final_results
    ]
    successful = [result for result in selected_results if result.get("ok")]
    usage = _summarize_usage(successful)
    summary = {
        "run_name": args.run_name,
        "model": args.model,
        "prompt": PROMPT,
        "window_seconds": args.window_seconds,
        "video_ids": args.video_id,
        "window_count": len(windows),
        "successful_count": len(successful),
        "failed_count": len(selected_results) - len(successful),
        "elapsed_seconds": round(time.time() - started_at, 3),
        "usage": usage,
        "manifest_path": str(manifest_path),
        "results_path": str(result_path),
    }
    summary_path.write_text(
        json.dumps(summary, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    print(json.dumps(summary, ensure_ascii=False), flush=True)
    return 0 if failures == 0 and len(successful) == len(windows) else 1


def _prepare_windows(
    *,
    video_ids: list[str],
    source_root: Path,
    run_dir: Path,
    window_seconds: int,
) -> list[dict[str, Any]]:
    windows: list[dict[str, Any]] = []
    for video_id in video_ids:
        audio_path = _find_audio_path(source_root / video_id)
        duration_seconds = _probe_duration(audio_path)
        clip_dir = run_dir / "clips" / video_id
        clip_dir.mkdir(parents=True, exist_ok=True)
        expected_count = max(1, int((duration_seconds + window_seconds - 0.001) // window_seconds))
        existing = sorted(clip_dir.glob("clip_*.mp3"))
        if len(existing) != expected_count:
            for path in existing:
                path.unlink()
            _segment_audio(audio_path, clip_dir, window_seconds)
            existing = sorted(clip_dir.glob("clip_*.mp3"))
        if len(existing) != expected_count:
            raise RuntimeError(
                f"Expected {expected_count} clips for {video_id}, found {len(existing)}"
            )
        for index, clip_path in enumerate(existing):
            start_seconds = index * window_seconds
            end_seconds = min(duration_seconds, start_seconds + window_seconds)
            windows.append(
                {
                    "window_id": f"{video_id}:{start_seconds:08.3f}-{end_seconds:08.3f}",
                    "video_id": video_id,
                    "start_seconds": round(start_seconds, 3),
                    "end_seconds": round(end_seconds, 3),
                    "duration_seconds": round(end_seconds - start_seconds, 3),
                    "clip_path": str(clip_path),
                }
            )
    return windows


def _find_audio_path(directory: Path) -> Path:
    candidates = sorted(
        path
        for path in directory.glob("audio.*")
        if path.is_file() and path.suffix not in {".json", ".json3", ".part", ".ytdl"}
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


def _segment_audio(audio_path: Path, clip_dir: Path, window_seconds: int) -> None:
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


def _label_window(window: dict[str, Any], model: str, api_key: str) -> dict[str, Any]:
    clip_path = Path(window["clip_path"])
    audio_b64 = base64.b64encode(clip_path.read_bytes()).decode("ascii")
    payload = {
        "contents": [
            {
                "role": "user",
                "parts": [
                    {"text": PROMPT},
                    {
                        "inlineData": {
                            "mimeType": "audio/mpeg",
                            "data": audio_b64,
                        }
                    },
                ],
            }
        ],
        "generationConfig": {
            "responseMimeType": "application/json",
            "responseSchema": RESPONSE_SCHEMA,
            "temperature": 0,
            "maxOutputTokens": 512,
        },
    }
    started_at = time.time()
    response = _post_with_retries(
        f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent",
        payload,
        {"x-goog-api-key": api_key},
    )
    candidate = (response.get("candidates") or [{}])[0]
    parts = candidate.get("content", {}).get("parts", [])
    text = "".join(part.get("text", "") for part in parts if not part.get("thought"))
    try:
        parsed = _parse_model_json(text)
    except (json.JSONDecodeError, ValueError) as exc:
        return {
            **window,
            "model": model,
            "ok": False,
            "error_type": type(exc).__name__,
            "error": str(exc),
            "raw_response_text": text,
            "usage": response.get("usageMetadata", {}),
            "finish_reason": candidate.get("finishReason"),
            "elapsed_seconds": round(time.time() - started_at, 3),
        }
    return {
        **window,
        "model": model,
        "ok": True,
        "heard_gurmukhi_words": str(parsed.get("heard_gurmukhi_words") or "").strip(),
        "confidence": parsed.get("confidence"),
        "has_intelligible_voice": parsed.get("has_intelligible_voice"),
        "notes": str(parsed.get("notes") or ""),
        "usage": response.get("usageMetadata", {}),
        "finish_reason": candidate.get("finishReason"),
        "elapsed_seconds": round(time.time() - started_at, 3),
    }


def _post_with_retries(
    url: str,
    payload: dict[str, Any],
    headers: dict[str, str],
    *,
    attempts: int = 7,
) -> dict[str, Any]:
    body = json.dumps(payload).encode("utf-8")
    for attempt in range(attempts):
        request = urllib.request.Request(
            url,
            data=body,
            headers={"content-type": "application/json", **headers},
            method="POST",
        )
        try:
            with urllib.request.urlopen(request, timeout=180) as response:
                return json.load(response)
        except urllib.error.HTTPError as exc:
            detail = exc.read().decode("utf-8", "replace")
            if exc.code not in {408, 429, 500, 502, 503, 504} or attempt == attempts - 1:
                raise RuntimeError(f"Gemini HTTP {exc.code}: {detail[:1000]}") from exc
            retry_after = exc.headers.get("retry-after")
            delay = float(retry_after) if retry_after else min(60.0, 2.0**attempt)
            time.sleep(delay)
        except (TimeoutError, urllib.error.URLError) as exc:
            if attempt == attempts - 1:
                raise
            time.sleep(min(60.0, 2.0**attempt))
    raise RuntimeError("Gemini request exhausted retries")


def _parse_model_json(text: str) -> dict[str, Any]:
    cleaned = text.strip()
    if cleaned.startswith("```"):
        lines = cleaned.splitlines()[1:]
        if lines and lines[-1].strip() == "```":
            lines = lines[:-1]
        cleaned = "\n".join(lines)
    parsed = json.loads(cleaned)
    if not isinstance(parsed, dict):
        raise ValueError("Gemini response JSON was not an object")
    return parsed


def _load_completed_results(path: Path) -> set[str]:
    return {
        window_id
        for window_id, result in _load_latest_results(path).items()
        if result.get("ok")
    }


def _load_latest_results(path: Path) -> dict[str, dict[str, Any]]:
    results: dict[str, dict[str, Any]] = {}
    if not path.exists():
        return results
    for raw_line in path.read_text(encoding="utf-8").splitlines():
        if not raw_line.strip():
            continue
        result = json.loads(raw_line)
        results[str(result["window_id"])] = result
    return results


def _summarize_usage(results: list[dict[str, Any]]) -> dict[str, int]:
    summary = {
        "audio_input_tokens": 0,
        "text_input_tokens": 0,
        "candidate_output_tokens": 0,
        "thinking_output_tokens": 0,
        "total_tokens": 0,
    }
    for result in results:
        usage = result.get("usage") or {}
        for detail in usage.get("promptTokensDetails") or []:
            modality = detail.get("modality")
            if modality == "AUDIO":
                summary["audio_input_tokens"] += int(detail.get("tokenCount") or 0)
            elif modality == "TEXT":
                summary["text_input_tokens"] += int(detail.get("tokenCount") or 0)
        summary["candidate_output_tokens"] += int(usage.get("candidatesTokenCount") or 0)
        summary["thinking_output_tokens"] += int(usage.get("thoughtsTokenCount") or 0)
        summary["total_tokens"] += int(usage.get("totalTokenCount") or 0)
    return summary


def _write_jsonl(path: Path, rows: list[dict[str, Any]]) -> None:
    with path.open("w", encoding="utf-8") as output:
        for row in rows:
            output.write(json.dumps(row, ensure_ascii=False, separators=(",", ":")))
            output.write("\n")


if __name__ == "__main__":
    raise SystemExit(main())
