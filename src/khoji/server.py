from __future__ import annotations

import json
import hashlib
import re
import subprocess
from collections import Counter
from datetime import UTC, datetime
from difflib import SequenceMatcher
from email import policy
from email.parser import BytesParser
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlencode, urlparse

from .asr import AudioTranscriber, extract_audio_window
from .canonical_graph import CanonicalGraphError, CanonicalGurmukhiIndex
from .gurmukhi_units import GurmukhiUnitRecord, compile_gurmukhi_unit_records
from .line_labels import (
    apply_line_click,
    finish_open_segment,
    label_segments,
    load_line_label_rows,
    reset_label_rows,
    write_line_label_rows,
)
from .label_repair_review import (
    DEFAULT_REPAIR_ROOT,
    audio_path as repair_audio_path,
    review_state as repair_review_state,
    save_review as save_repair_review,
)
from .label_corrections import (
    CorrectionConflict, canonical_shabad, correction_examples,
    correction_state, save_correction,
)
from .phase1 import DEFAULT_TRANSLATION_LANGUAGE, Phase1Identifier
from .phase2 import SequenceSmoother
from .recordings import RecordingLabel, load_recording_manifest, register_recording
from .sgpc_harmandir_sahib import SOURCE_COLLECTION as SGPC_SOURCE_COLLECTION
from .youtube_caption_teacher import (
    SOURCE_TYPE as YOUTUBE_CAPTION_TEACHER_SOURCE,
    _loose_gurmukhi_key,
    normalize_caption_word,
    proposal_is_reviewable,
    sanitize_caption_text,
    split_caption_words,
)


REPO_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_STATIC_DIR = REPO_ROOT / "web"
DEFAULT_RECORDING_MANIFEST = REPO_ROOT / "data/phase1/recordings/manifest.jsonl"
DEFAULT_CALIBRATION_ROOT = REPO_ROOT / "data/phase1/sanitizer_refinement"
_PHRASE_PROPOSAL_CACHE: dict[tuple[str, int, int], list[dict[str, Any]]] = {}

CALIBRATION_REVIEW_QUEUES = (
    {
        "id": "human_review",
        "label": "All human review",
        "classifications": (
            "candidate_conflict",
            "sanitizer_underperforms_raw",
            "sanitizer_abstains",
            "partial_agreement",
            "low_agreement",
        ),
    },
    {
        "id": "errors",
        "label": "High-confidence errors",
        "classifications": ("candidate_conflict", "sanitizer_underperforms_raw"),
    },
    {
        "id": "abstentions",
        "label": "Sanitizer abstentions",
        "classifications": ("sanitizer_abstains",),
    },
    {
        "id": "uncertain",
        "label": "Partial or low agreement",
        "classifications": ("partial_agreement", "low_agreement"),
    },
    {
        "id": "model_retry",
        "label": "Model retry or exclusion",
        "classifications": ("model_failure", "model_text_too_short", "no_intelligible_voice"),
    },
    {
        "id": "confirmed",
        "label": "Confirmed agreement",
        "classifications": ("sanitizer_agrees",),
    },
    {"id": "all", "label": "All eligible windows", "classifications": ()},
)


class KhojiServerError(ValueError):
    pass


def run_server(
    *,
    corpus_path: str | Path,
    manifest_path: str | Path | None,
    host: str = "127.0.0.1",
    port: int = 8765,
    static_dir: str | Path = DEFAULT_STATIC_DIR,
    audio_transcriber: AudioTranscriber | None = None,
    recording_manifest_path: str | Path = DEFAULT_RECORDING_MANIFEST,
    calibration_root: str | Path = DEFAULT_CALIBRATION_ROOT,
) -> None:
    server = create_server(
        corpus_path=corpus_path,
        manifest_path=manifest_path,
        host=host,
        port=port,
        static_dir=static_dir,
        audio_transcriber=audio_transcriber,
        recording_manifest_path=recording_manifest_path,
        calibration_root=calibration_root,
    )
    print(f"Khoji server listening on http://{host}:{port}")
    server.serve_forever()


def create_server(
    *,
    corpus_path: str | Path,
    manifest_path: str | Path | None,
    host: str = "127.0.0.1",
    port: int = 8765,
    static_dir: str | Path = DEFAULT_STATIC_DIR,
    audio_transcriber: AudioTranscriber | None = None,
    recording_manifest_path: str | Path = DEFAULT_RECORDING_MANIFEST,
    calibration_root: str | Path = DEFAULT_CALIBRATION_ROOT,
) -> ThreadingHTTPServer:
    identifier = Phase1Identifier(
        corpus_path,
        manifest_path,
        audio_transcriber=audio_transcriber,
    )
    canonical_index = CanonicalGurmukhiIndex(
        compile_gurmukhi_unit_records(identifier.shabads)
    )
    handler = _make_handler(
        identifier,
        canonical_index,
        Path(static_dir),
        Path(recording_manifest_path),
        Path(calibration_root),
    )
    return ThreadingHTTPServer((host, port), handler)


def _make_handler(
    identifier: Phase1Identifier,
    canonical_index: CanonicalGurmukhiIndex,
    static_dir: Path,
    recording_manifest_path: Path,
    calibration_root: Path,
):
    live_sessions: dict[str, SequenceSmoother] = {}
    corpus_sha256 = hashlib.sha256(identifier.corpus_path.read_bytes()).hexdigest()

    class KhojiRequestHandler(BaseHTTPRequestHandler):
        server_version = "KhojiHTTP/0.1"

        def do_GET(self) -> None:
            parsed = urlparse(self.path)
            if parsed.path == "/api/canonical-shabad":
                try:
                    sid = (parse_qs(parsed.query).get("shabad_id") or [""])[0]
                    self._send_json({"ok": True, "shabad_id": sid,
                                     "lines": canonical_shabad(canonical_index, sid)})
                except (ValueError, KeyError) as exc:
                    self._send_json({"ok": False, "error": str(exc)}, status=HTTPStatus.BAD_REQUEST)
                return
            if parsed.path in {"/api/repair-review-state", "/api/repair-audio", "/api/repair-correction-examples"}:
                query = parse_qs(parsed.query)
                run_id = (query.get("run_id") or [""])[0]
                try:
                    if parsed.path == "/api/repair-review-state":
                        result = repair_review_state(DEFAULT_REPAIR_ROOT, run_id)
                        result.update(correction_state(DEFAULT_REPAIR_ROOT, result["run_id"], canonical_index))
                        self._send_json(result)
                    elif parsed.path == "/api/repair-correction-examples":
                        self._send_json(correction_examples(DEFAULT_REPAIR_ROOT, run_id, canonical_index))
                    else:
                        path = repair_audio_path(DEFAULT_REPAIR_ROOT, run_id, (query.get("window_id") or [""])[0])
                        self._send_binary_file(path)
                except (ValueError, KeyError, OSError) as exc:
                    self._send_json({"ok": False, "error": str(exc)}, status=HTTPStatus.BAD_REQUEST)
                return
            if parsed.path == "/api/health":
                self._send_json(
                    {"ok": True, "clips": len(identifier.clips), "live_sessions": len(live_sessions)}
                )
                return
            if parsed.path == "/api/labeler-state":
                query = parse_qs(parsed.query)
                recording_id = (query.get("recording_id") or [""])[0]
                shabad_id = (query.get("shabad_id") or [""])[0]
                self._send_json(
                    _labeler_state(
                        identifier,
                        canonical_index,
                        recording_manifest_path,
                        recording_id=recording_id,
                        shabad_id=shabad_id,
                    )
                )
                return
            if parsed.path == "/api/mobile-review-state":
                query = parse_qs(parsed.query)
                recording_id = (query.get("recording_id") or [""])[0]
                shabad_id = (query.get("shabad_id") or [""])[0]
                review_mode = (query.get("review_mode") or ["unreviewed"])[0]
                proposal_offset = _parse_nonnegative_int(
                    (query.get("proposal_offset") or ["0"])[0],
                    default=0,
                )
                proposal_limit = _parse_bounded_int(
                    (query.get("proposal_limit") or ["250"])[0],
                    default=250,
                    minimum=25,
                    maximum=1000,
                )
                self._send_json(
                    _mobile_review_state(
                        identifier,
                        canonical_index,
                        recording_manifest_path,
                        recording_id=recording_id,
                        shabad_id=shabad_id,
                        review_mode=review_mode,
                        proposal_offset=proposal_offset,
                        proposal_limit=proposal_limit,
                    )
                )
                return
            if parsed.path == "/api/mobile-review-self-test":
                query = parse_qs(parsed.query)
                recording_id = (query.get("recording_id") or [""])[0]
                self._send_json(
                    _mobile_review_self_test(
                        identifier,
                        canonical_index,
                        recording_manifest_path,
                        recording_id=recording_id,
                    )
                )
                return
            if parsed.path == "/api/calibration-review-state":
                query = parse_qs(parsed.query)
                try:
                    self._send_json(
                        _calibration_review_state(
                            calibration_root,
                            run_id=(query.get("run_id") or [""])[0],
                            queue=(query.get("queue") or ["human_review"])[0],
                            classification=(query.get("classification") or [""])[0],
                            video_id=(query.get("video_id") or [""])[0],
                            offset=_parse_nonnegative_int(
                                (query.get("offset") or ["0"])[0],
                                default=0,
                            ),
                            limit=_parse_bounded_int(
                                (query.get("limit") or ["1000"])[0],
                                default=1000,
                                minimum=1,
                                maximum=1000,
                            ),
                        )
                    )
                except (KhojiServerError, json.JSONDecodeError, ValueError) as exc:
                    self._send_json(
                        {"ok": False, "error": str(exc)},
                        status=HTTPStatus.BAD_REQUEST,
                    )
                return
            if parsed.path == "/api/calibration-window-audio":
                query = parse_qs(parsed.query)
                try:
                    audio_path = _calibration_window_audio_path(
                        calibration_root,
                        run_id=(query.get("run_id") or [""])[0],
                        window_id=(query.get("window_id") or [""])[0],
                    )
                except (KhojiServerError, json.JSONDecodeError, ValueError) as exc:
                    self._send_json(
                        {"ok": False, "error": str(exc)},
                        status=HTTPStatus.BAD_REQUEST,
                    )
                    return
                self._send_binary_file(audio_path)
                return
            if parsed.path == "/api/search-lines":
                query = parse_qs(parsed.query)
                search_query = (query.get("q") or [""])[0]
                top_k = _parse_top_k((query.get("top_k") or ["20"])[0], default=20)
                self._send_json(
                    _search_lines(
                        identifier,
                        canonical_index,
                        query=search_query,
                        top_k=top_k,
                    )
                )
                return
            if parsed.path == "/api/recording-audio":
                query = parse_qs(parsed.query)
                recording_id = (query.get("recording_id") or [""])[0]
                recording = _recording_by_id(recording_manifest_path, recording_id)
                self._send_binary_file(_recording_audio_path(recording_manifest_path, recording))
                return
            if parsed.path == "/api/proposal-audio":
                query = parse_qs(parsed.query)
                recording_id = (query.get("recording_id") or [""])[0]
                proposal_id = (query.get("proposal_id") or [""])[0]
                pad_before_ms = _parse_bounded_int(
                    (query.get("pad_before_ms") or ["1500"])[0],
                    default=1500,
                    minimum=0,
                    maximum=15000,
                )
                pad_after_ms = _parse_bounded_int(
                    (query.get("pad_after_ms") or ["3000"])[0],
                    default=3000,
                    minimum=0,
                    maximum=30000,
                )
                clip = _proposal_audio_clip(
                    recording_manifest_path,
                    canonical_index,
                    recording_id=recording_id,
                    proposal_id=proposal_id,
                    pad_before_ms=pad_before_ms,
                    pad_after_ms=pad_after_ms,
                )
                self._send_bytes(clip, content_type="audio/mpeg")
                return
            if parsed.path == "/":
                self._send_static_file(static_dir / "index.html")
                return
            if parsed.path == "/labeler":
                self._send_static_file(static_dir / "labeler.html")
                return
            if parsed.path == "/repair-review":
                self._send_static_file(static_dir / "repair-review.html")
                return
            if parsed.path == "/mobile-review":
                self._send_static_file(static_dir / "mobile-review.html")
                return
            if parsed.path == "/calibration-review":
                self._send_static_file(static_dir / "calibration-review.html")
                return
            static_path = (static_dir / parsed.path.lstrip("/")).resolve()
            if not _is_relative_to(static_path, static_dir.resolve()):
                self._send_error(HTTPStatus.FORBIDDEN, "Forbidden")
                return
            self._send_static_file(static_path)

        def do_POST(self) -> None:
            parsed = urlparse(self.path)
            if parsed.path in {"/api/repair-review", "/api/repair-correction"}:
                try:
                    if not 0 < int(self.headers.get("Content-Length", "0")) <= 16384:
                        raise ValueError("Invalid audit request size")
                    if self.headers.get_content_type() != "application/json":
                        raise ValueError("Expected application/json audit request")
                    origin = self.headers.get("Origin")
                    if origin and urlparse(origin).netloc != self.headers.get("Host"):
                        raise ValueError("Cross-origin audit writes are not allowed")
                    payload = self._read_json()
                    if parsed.path == "/api/repair-correction":
                        self._send_json(save_correction(DEFAULT_REPAIR_ROOT, payload, canonical_index, corpus_sha256))
                    else:
                        self._send_json(save_repair_review(DEFAULT_REPAIR_ROOT, payload))
                except CorrectionConflict as exc:
                    self._send_json({"ok": False, "error": str(exc)}, status=HTTPStatus.CONFLICT)
                except (ValueError, KeyError, OSError) as exc:
                    self._send_json({"ok": False, "error": str(exc)}, status=HTTPStatus.BAD_REQUEST)
                return
            try:
                if parsed.path == "/api/identify-audio":
                    body = self.rfile.read(int(self.headers.get("Content-Length", "0")))
                    audio_bytes, fields = _extract_audio_request(
                        body,
                        self.headers.get("Content-Type", ""),
                    )
                    audio_bytes = _requested_audio_window(audio_bytes, fields)
                    language = fields.get("translation_language", DEFAULT_TRANSLATION_LANGUAGE)
                    result = identifier.identify_audio(
                        audio_bytes,
                        translation_language=language,
                        within_shabad_id=_within_shabad_id(fields),
                    )
                    self._send_json(result)
                    return
                if parsed.path == "/api/recording-upload":
                    body = self.rfile.read(int(self.headers.get("Content-Length", "0")))
                    audio_bytes, fields = _extract_audio_request(
                        body,
                        self.headers.get("Content-Type", ""),
                    )
                    result = _recording_upload(
                        identifier,
                        canonical_index,
                        recording_manifest_path,
                        audio_bytes=audio_bytes,
                        filename=fields.get("_audio_filename", "recording"),
                        recording_id=fields.get("recording_id", ""),
                    )
                    self._send_json(result)
                    return
                if parsed.path == "/api/live-chunk":
                    body = self.rfile.read(int(self.headers.get("Content-Length", "0")))
                    audio_bytes, fields = _extract_audio_request(
                        body,
                        self.headers.get("Content-Type", ""),
                    )
                    audio_bytes = _requested_audio_window(audio_bytes, fields)
                    query = parse_qs(parsed.query)
                    session_id = (
                        fields.get("session_id")
                        or (query.get("session_id") or ["default"])[0]
                        or "default"
                    )
                    language = fields.get("translation_language", DEFAULT_TRANSLATION_LANGUAGE)
                    raw_result = identifier.identify_audio(
                        audio_bytes,
                        translation_language=language,
                        within_shabad_id=_within_shabad_id(fields),
                    )
                    smoother = live_sessions.setdefault(
                        session_id,
                        SequenceSmoother(identifier),
                    )
                    result = smoother.update(
                        raw_result,
                        translation_language=language,
                    )
                    result["session_id"] = session_id
                    result["latest_query"] = raw_result.get("query", "")
                    if raw_result.get("asr") is not None:
                        result["latest_asr"] = raw_result["asr"]
                    self._send_json(result)
                    return
                if parsed.path == "/api/identify-text":
                    payload = self._read_json()
                    query = str(payload.get("query", ""))
                    language = str(
                        payload.get("translation_language", DEFAULT_TRANSLATION_LANGUAGE)
                    )
                    self._send_json(
                        identifier.identify_text(query, translation_language=language)
                    )
                    return
                if parsed.path == "/api/label-line-click":
                    payload = self._read_json()
                    result = _label_line_click(
                        identifier,
                        canonical_index,
                        recording_manifest_path,
                        recording_id=str(payload["recording_id"]),
                        line_id=str(payload["line_id"]),
                        time_s=float(payload["time_s"]),
                        state=str(payload.get("state", "line")),
                        word_start_index=payload.get("word_start_index"),
                        word_end_index=payload.get("word_end_index"),
                        phrase_note=str(payload.get("phrase_note", "")),
                        replace_active=bool(payload.get("replace_active", False)),
                    )
                    self._send_json(result)
                    return
                if parsed.path == "/api/label-finish":
                    payload = self._read_json()
                    result = _label_finish(
                        identifier,
                        canonical_index,
                        recording_manifest_path,
                        recording_id=str(payload["recording_id"]),
                        time_s=float(payload["time_s"]),
                    )
                    self._send_json(result)
                    return
                if parsed.path == "/api/label-reset":
                    payload = self._read_json()
                    result = _label_reset(
                        identifier,
                        canonical_index,
                        recording_manifest_path,
                        recording_id=str(payload["recording_id"]),
                        shabad_id=str(payload.get("shabad_id", "")),
                    )
                    self._send_json(result)
                    return
                if parsed.path == "/api/caption-review":
                    payload = self._read_json()
                    result = _caption_review(
                        identifier,
                        canonical_index,
                        recording_manifest_path,
                        recording_id=str(payload["recording_id"]),
                        proposal_id=str(payload["proposal_id"]),
                        action=str(payload["action"]),
                        corrected_line_id=str(payload.get("corrected_line_id", "")),
                        note=str(payload.get("note", "")),
                    )
                    self._send_json(result)
                    return
            except (
                CanonicalGraphError,
                KhojiServerError,
                KeyError,
                RuntimeError,
                ValueError,
                json.JSONDecodeError,
            ) as exc:
                self._send_json({"ok": False, "error": str(exc)}, status=HTTPStatus.BAD_REQUEST)
                return
            self._send_error(HTTPStatus.NOT_FOUND, "Not found")

        def _read_json(self) -> dict[str, Any]:
            length = int(self.headers.get("Content-Length", "0"))
            raw = self.rfile.read(length)
            return json.loads(raw.decode("utf-8"))

        def _send_json(
            self,
            payload: dict[str, Any],
            *,
            status: HTTPStatus = HTTPStatus.OK,
        ) -> None:
            body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Access-Control-Allow-Origin", "*")
            self.end_headers()
            self.wfile.write(body)

        def _send_static_file(self, path: Path) -> None:
            if not path.exists() or not path.is_file():
                self._send_error(HTTPStatus.NOT_FOUND, "Not found")
                return
            content_type = _content_type(path)
            body = path.read_bytes()
            self.send_response(HTTPStatus.OK)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def _send_binary_file(self, path: Path) -> None:
            if not path.exists() or not path.is_file():
                self._send_error(HTTPStatus.NOT_FOUND, "Not found")
                return
            file_size = path.stat().st_size
            range_header = self.headers.get("Range", "")
            if range_header:
                byte_range = _parse_range_header(range_header, file_size)
                if byte_range is None:
                    self.send_response(HTTPStatus.REQUESTED_RANGE_NOT_SATISFIABLE)
                    self.send_header("Content-Range", f"bytes */{file_size}")
                    self.send_header("Accept-Ranges", "bytes")
                    self.end_headers()
                    return
                start, end = byte_range
                length = end - start + 1
                self.send_response(HTTPStatus.PARTIAL_CONTENT)
                self.send_header("Content-Type", _content_type(path))
                self.send_header("Content-Length", str(length))
                self.send_header("Content-Range", f"bytes {start}-{end}/{file_size}")
                self.send_header("Accept-Ranges", "bytes")
                self.end_headers()
                with path.open("rb") as file:
                    file.seek(start)
                    _copy_file_to_response(file, self.wfile, remaining=length)
                return

            self.send_response(HTTPStatus.OK)
            self.send_header("Content-Type", _content_type(path))
            self.send_header("Content-Length", str(file_size))
            self.send_header("Accept-Ranges", "bytes")
            self.end_headers()
            with path.open("rb") as file:
                _copy_file_to_response(file, self.wfile, remaining=file_size)

        def _send_bytes(
            self,
            body: bytes,
            *,
            content_type: str,
            status: HTTPStatus = HTTPStatus.OK,
        ) -> None:
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "private, max-age=300")
            self.send_header("Access-Control-Allow-Origin", "*")
            self.end_headers()
            try:
                self.wfile.write(body)
            except (BrokenPipeError, ConnectionResetError):
                pass

        def _send_error(self, status: HTTPStatus, message: str) -> None:
            self._send_json({"ok": False, "error": message}, status=status)

        def log_message(self, format: str, *args: Any) -> None:
            print(f"{self.address_string()} - {format % args}")

    return KhojiRequestHandler


def _calibration_review_state(
    calibration_root: Path,
    *,
    run_id: str = "",
    queue: str = "human_review",
    classification: str = "",
    video_id: str = "",
    offset: int = 0,
    limit: int = 1000,
) -> dict[str, Any]:
    run_dirs = _calibration_run_dirs(calibration_root)
    runs = [_calibration_run_payload(run_dir) for run_dir in run_dirs]
    if not run_dirs:
        return {
            "ok": True,
            "available": False,
            "runs": [],
            "run": None,
            "queues": [],
            "classifications": [],
            "videos": [],
            "windows": [],
            "page": {
                "offset": 0,
                "limit": limit,
                "returned": 0,
                "total": 0,
                "eligible_total": 0,
                "excluded_short_total": 0,
                "has_more": False,
            },
        }

    selected_run = _select_calibration_run(run_dirs, run_id)
    report_path = selected_run / "calibration_report.jsonl"
    all_rows = _load_jsonl_payload(report_path, limit=100000)
    eligible_rows = [
        row for row in all_rows if float(row.get("duration_seconds") or 0) >= 5.0
    ]
    eligible_rows.sort(
        key=lambda row: (
            str(row.get("video_id", "")),
            float(row.get("start_seconds") or 0),
            str(row.get("window_id", "")),
        )
    )

    queue_ids = {str(item["id"]) for item in CALIBRATION_REVIEW_QUEUES}
    selected_queue = queue if queue in queue_ids else "human_review"
    available_classifications = {
        str(row.get("classification", ""))
        for row in eligible_rows
        if row.get("classification")
    }
    if classification and classification not in available_classifications:
        raise KhojiServerError(f"Unknown calibration classification: {classification}")

    video_counts = Counter(str(row.get("video_id", "")) for row in eligible_rows)
    if video_id and video_id not in video_counts:
        raise KhojiServerError(f"Unknown calibration video: {video_id}")
    video_rows = [
        row for row in eligible_rows if not video_id or str(row.get("video_id", "")) == video_id
    ]
    classification_counts = Counter(
        str(row.get("classification", "")) for row in video_rows
    )
    queue_payloads = [
        {
            "id": str(queue_definition["id"]),
            "label": str(queue_definition["label"]),
            "count": sum(
                1
                for row in video_rows
                if _calibration_row_matches_queue(row, str(queue_definition["id"]))
            ),
        }
        for queue_definition in CALIBRATION_REVIEW_QUEUES
    ]

    filtered_rows = [
        row
        for row in video_rows
        if _calibration_row_matches_queue(row, selected_queue)
        and (
            not classification
            or str(row.get("classification", "")) == classification
        )
    ]
    page_limit = max(1, min(limit, 1000))
    page_offset = _proposal_page_offset(
        requested_offset=offset,
        total=len(filtered_rows),
        page_limit=page_limit,
    )
    page_rows = filtered_rows[page_offset : page_offset + page_limit]
    summary = _load_json_payload(selected_run / "calibration_summary.json")
    return {
        "ok": True,
        "available": True,
        "runs": runs,
        "run": {
            "run_id": selected_run.name,
            "summary": summary,
        },
        "selected": {
            "queue": selected_queue,
            "classification": classification,
            "video_id": video_id,
        },
        "queues": queue_payloads,
        "classifications": [
            {
                "id": name,
                "label": name.replace("_", " "),
                "count": classification_counts[name],
            }
            for name in sorted(classification_counts)
        ],
        "videos": [
            {"video_id": name, "count": video_counts[name]}
            for name in sorted(video_counts)
        ],
        "windows": [
            _calibration_window_payload(row, run_id=selected_run.name)
            for row in page_rows
        ],
        "page": {
            "offset": page_offset,
            "limit": page_limit,
            "returned": len(page_rows),
            "total": len(filtered_rows),
            "eligible_total": len(eligible_rows),
            "excluded_short_total": len(all_rows) - len(eligible_rows),
            "has_more": page_offset + page_limit < len(filtered_rows),
        },
    }


def _calibration_run_dirs(calibration_root: Path) -> list[Path]:
    if not calibration_root.exists() or not calibration_root.is_dir():
        return []
    return sorted(
        (
            report_path.parent
            for report_path in calibration_root.glob("*/calibration_report.jsonl")
            if report_path.is_file()
        ),
        key=lambda path: path.name,
        reverse=True,
    )


def _select_calibration_run(run_dirs: list[Path], run_id: str) -> Path:
    if not run_id:
        return run_dirs[0]
    for run_dir in run_dirs:
        if run_dir.name == run_id:
            return run_dir
    raise KhojiServerError(f"Unknown calibration run: {run_id}")


def _calibration_run_payload(run_dir: Path) -> dict[str, Any]:
    summary = _load_json_payload(run_dir / "calibration_summary.json")
    return {
        "run_id": run_dir.name,
        "label": run_dir.name.replace("_", " "),
        "window_count": int(summary.get("window_count") or 0),
        "eligible_window_count": int(summary.get("eligible_window_count") or 0),
    }


def _calibration_row_matches_queue(row: dict[str, Any], queue: str) -> bool:
    if queue == "all":
        return True
    classification = str(row.get("classification", ""))
    for queue_definition in CALIBRATION_REVIEW_QUEUES:
        if queue_definition["id"] == queue:
            return classification in queue_definition["classifications"]
    return False


def _calibration_window_payload(row: dict[str, Any], *, run_id: str) -> dict[str, Any]:
    window_id = str(row.get("window_id", ""))
    video_id = str(row.get("video_id", ""))
    start_seconds = max(0, int(float(row.get("start_seconds") or 0)))
    return {
        **row,
        "audio_url": "/api/calibration-window-audio?" + urlencode(
            {"run_id": run_id, "window_id": window_id}
        ),
        "youtube_url": "https://www.youtube.com/watch?" + urlencode(
            {"v": video_id, "t": f"{start_seconds}s"}
        ),
    }


def _calibration_window_audio_path(
    calibration_root: Path,
    *,
    run_id: str,
    window_id: str,
) -> Path:
    if not window_id:
        raise KhojiServerError("Calibration window_id is required")
    run_dirs = _calibration_run_dirs(calibration_root)
    if not run_dirs:
        raise KhojiServerError("No calibration reports found")
    selected_run = _select_calibration_run(run_dirs, run_id)
    rows = _load_jsonl_payload(selected_run / "calibration_report.jsonl", limit=100000)
    row = next(
        (candidate for candidate in rows if str(candidate.get("window_id", "")) == window_id),
        None,
    )
    if row is None:
        raise KhojiServerError(f"Unknown calibration window: {window_id}")
    raw_clip_value = str(row.get("clip_path", "")).strip()
    if not raw_clip_value:
        raise KhojiServerError(f"Calibration window has no clip path: {window_id}")
    raw_clip_path = Path(raw_clip_value)

    candidates = [raw_clip_path] if raw_clip_path.is_absolute() else [
        REPO_ROOT / raw_clip_path,
        selected_run / raw_clip_path,
    ]
    allowed_roots = ((REPO_ROOT / "data").resolve(), calibration_root.resolve())
    for candidate in candidates:
        resolved = candidate.resolve()
        if not any(_is_relative_to(resolved, root) for root in allowed_roots):
            continue
        if resolved.exists() and resolved.is_file():
            return resolved
    raise KhojiServerError(f"Calibration audio clip not found: {raw_clip_path}")


def _labeler_state(
    identifier: Phase1Identifier,
    canonical_index: CanonicalGurmukhiIndex,
    recording_manifest_path: Path,
    *,
    recording_id: str = "",
    shabad_id: str = "",
) -> dict[str, Any]:
    recording = _recording_by_id(recording_manifest_path, recording_id)
    label_path = _recording_label_path(recording_manifest_path, recording)
    labels = label_segments(load_line_label_rows(label_path))
    shabad = _active_labeler_shabad(
        identifier,
        recording_manifest_path,
        recording,
        labels,
        preferred_shabad_id=shabad_id,
    )
    return {
        "ok": True,
        "recording": {
            "recording_id": recording.recording_id,
            "shabad_id": recording.shabad_id,
            "audio_path": recording.audio_path,
            "duration_ms": recording.duration_ms,
            "label_path": str(label_path),
            "audio_url": f"/api/recording-audio?recording_id={recording.recording_id}",
        },
        "recordings": _recording_list_payload(identifier, recording_manifest_path),
        "shabad": _label_shabad_payload(shabad, canonical_index) if shabad is not None else None,
        "shabad_navigation": _shabad_navigation_payload(identifier, shabad),
        "labels": labels,
        "caption_teacher": _caption_teacher_payload(recording_manifest_path, recording),
    }


def _mobile_review_state(
    identifier: Phase1Identifier,
    canonical_index: CanonicalGurmukhiIndex,
    recording_manifest_path: Path,
    *,
    recording_id: str = "",
    shabad_id: str = "",
    review_mode: str = "unreviewed",
    proposal_offset: int = 0,
    proposal_limit: int = 250,
) -> dict[str, Any]:
    recording = _mobile_review_recording(recording_manifest_path, recording_id)
    label_path = _recording_label_path(recording_manifest_path, recording)
    labels = label_segments(load_line_label_rows(label_path))
    shabad = _active_labeler_shabad(
        identifier,
        recording_manifest_path,
        recording,
        labels,
        preferred_shabad_id=shabad_id,
    )
    return {
        "ok": True,
        "recording": {
            "recording_id": recording.recording_id,
            "shabad_id": recording.shabad_id,
            "audio_path": recording.audio_path,
            "duration_ms": recording.duration_ms,
            "label_path": str(label_path),
            "audio_url": f"/api/recording-audio?recording_id={recording.recording_id}",
        },
        "recordings": _mobile_recording_list_payload(identifier, recording_manifest_path),
        "shabad": _label_shabad_payload(shabad, canonical_index) if shabad is not None else None,
        "labels": labels,
        "caption_teacher": _caption_teacher_payload(
            recording_manifest_path,
            recording,
            canonical_index=canonical_index,
            phrase_review=True,
            include_tokens=False,
            include_summary=False,
            proposal_limit=proposal_limit,
            proposal_offset=proposal_offset,
            review_mode=review_mode,
        ),
    }


def _mobile_review_self_test(
    identifier: Phase1Identifier,
    canonical_index: CanonicalGurmukhiIndex,
    recording_manifest_path: Path,
    *,
    recording_id: str = "",
) -> dict[str, Any]:
    recording = _mobile_review_recording(recording_manifest_path, recording_id)
    audio_path = _recording_audio_path(recording_manifest_path, recording)
    label_path = _recording_label_path(recording_manifest_path, recording)
    notes = _parse_recording_notes(recording.notes)
    teacher = _caption_teacher_payload(
        recording_manifest_path,
        recording,
        canonical_index=canonical_index,
        phrase_review=True,
        include_tokens=False,
        include_summary=False,
        proposal_limit=1,
        review_mode="all",
    )
    dominant_shabad_id = str(teacher.get("dominant_shabad_id") or recording.shabad_id or "")
    checks = [
        _self_test_check(
            "recording_manifest",
            recording_manifest_path.exists(),
            str(recording_manifest_path),
        ),
        _self_test_check(
            "recording_selected",
            bool(recording.recording_id),
            recording.recording_id,
        ),
        _self_test_check(
            "audio_file",
            audio_path.exists() and audio_path.is_file() and audio_path.stat().st_size > 0,
            str(audio_path),
        ),
        _self_test_check(
            "caption_teacher",
            bool(teacher.get("available")),
            str(teacher.get("source_type") or ""),
        ),
        _self_test_check(
            "reviewable_proposals",
            int(teacher.get("proposal_page", {}).get("reviewable_total") or 0) > 0,
            str(teacher.get("proposal_page", {}).get("reviewable_total") or 0),
        ),
        _self_test_check(
            "canonical_shabad",
            bool(dominant_shabad_id and _identifier_has_shabad(identifier, dominant_shabad_id)),
            dominant_shabad_id,
        ),
        _self_test_check(
            "review_log_parent",
            _caption_review_path(recording_manifest_path, recording).parent.exists(),
            str(_caption_review_path(recording_manifest_path, recording).parent),
        ),
    ]
    return {
        "ok": all(check["ok"] for check in checks),
        "recording": {
            "recording_id": recording.recording_id,
            "audio_url": f"/api/recording-audio?recording_id={recording.recording_id}",
            "audio_path": str(audio_path),
            "audio_size_bytes": audio_path.stat().st_size if audio_path.exists() else 0,
            "duration_ms": recording.duration_ms,
            "label_path": str(label_path),
            "review_path": str(_caption_review_path(recording_manifest_path, recording)),
        },
        "caption_teacher": {
            "available": bool(teacher.get("available")),
            "source_collection": str(teacher.get("source_collection") or ""),
            "content_kind": str(teacher.get("content_kind") or ""),
            "video_id": str(teacher.get("video_id") or ""),
            "title": str(teacher.get("title") or ""),
            "dominant_shabad_id": dominant_shabad_id,
            "proposal_page": teacher.get("proposal_page", {}),
            "review_counts": teacher.get("review_counts", {}),
        },
        "server": {
            "range_audio": True,
            "review_endpoint": "/api/caption-review",
            "writes_review_log": False,
            "source_collection": _recording_source_collection(recording),
            "notes_source_type": str(notes.get("source_type") or ""),
        },
        "checks": checks,
    }


def _self_test_check(name: str, ok: bool, detail: str = "") -> dict[str, Any]:
    return {"name": name, "ok": bool(ok), "detail": detail}


def _identifier_has_shabad(identifier: Phase1Identifier, shabad_id: str) -> bool:
    try:
        identifier.shabad_by_id(shabad_id)
    except KeyError:
        return False
    return True


def _recording_upload(
    identifier: Phase1Identifier,
    canonical_index: CanonicalGurmukhiIndex,
    recording_manifest_path: Path,
    *,
    audio_bytes: bytes,
    filename: str,
    recording_id: str = "",
) -> dict[str, Any]:
    if not audio_bytes:
        raise KhojiServerError("Uploaded media is empty")
    recording_id = recording_id or _recording_id_from_filename(filename)
    suffix = _safe_suffix(filename)
    audio_dir = recording_manifest_path.parent / "audio"
    audio_dir.mkdir(parents=True, exist_ok=True)
    audio_path = audio_dir / f"{recording_id}{suffix}"
    audio_path.write_bytes(audio_bytes)
    register_recording(
        audio_path=audio_path,
        manifest_path=recording_manifest_path,
        recording_id=recording_id,
        shabad_id="",
        kind="kirtan",
        split="dev",
        has_vocals=True,
        source="local_upload",
        notes=f"Uploaded from Khoji labeler as {filename}",
    )
    return _labeler_state(
        identifier,
        canonical_index,
        recording_manifest_path,
        recording_id=recording_id,
    )


def _label_line_click(
    identifier: Phase1Identifier,
    canonical_index: CanonicalGurmukhiIndex,
    recording_manifest_path: Path,
    *,
    recording_id: str,
    line_id: str,
    time_s: float,
    state: str = "line",
    word_start_index: Any = None,
    word_end_index: Any = None,
    phrase_note: str = "",
    replace_active: bool = False,
) -> dict[str, Any]:
    recording = _recording_by_id(recording_manifest_path, recording_id)
    shabad = identifier.shabad_for_line_id(line_id)
    canonical_line = canonical_index.by_line_id[line_id]
    if word_start_index not in {None, ""} or word_end_index not in {None, ""}:
        if word_start_index in {None, ""} or word_end_index in {None, ""}:
            raise ValueError("Word range requires both start and end indexes")
        canonical_index.word_range(line_id, int(word_start_index), int(word_end_index))
    label_path = _recording_label_path(recording_manifest_path, recording)
    rows = apply_line_click(
        load_line_label_rows(label_path),
        shabad,
        recording_id=recording.recording_id,
        audio_path=recording.audio_path,
        line_id=line_id,
        time_s=time_s,
        state=state,
        word_start_index=word_start_index,
        word_end_index=word_end_index,
        phrase_note=phrase_note,
        replace_active=replace_active,
        text=canonical_line.gurmukhi,
        word_units=canonical_line.word_units,
    )
    write_line_label_rows(rows, label_path)
    return _labeler_state(
        identifier,
        canonical_index,
        recording_manifest_path,
        recording_id=recording_id,
    )


def _search_lines(
    identifier: Phase1Identifier,
    canonical_index: CanonicalGurmukhiIndex,
    *,
    query: str,
    top_k: int,
) -> dict[str, Any]:
    results = identifier.search_all_lines(query, top_k=top_k)
    return {
        "ok": True,
        "query": query,
        "results": [
            _label_search_result_payload(identifier, canonical_index, candidate)
            for candidate in results
            if candidate.score > 0
        ],
    }


def _label_finish(
    identifier: Phase1Identifier,
    canonical_index: CanonicalGurmukhiIndex,
    recording_manifest_path: Path,
    *,
    recording_id: str,
    time_s: float,
) -> dict[str, Any]:
    recording = _recording_by_id(recording_manifest_path, recording_id)
    label_path = _recording_label_path(recording_manifest_path, recording)
    rows = finish_open_segment(load_line_label_rows(label_path), time_s=time_s)
    write_line_label_rows(rows, label_path)
    return _labeler_state(
        identifier,
        canonical_index,
        recording_manifest_path,
        recording_id=recording_id,
    )


def _label_reset(
    identifier: Phase1Identifier,
    canonical_index: CanonicalGurmukhiIndex,
    recording_manifest_path: Path,
    *,
    recording_id: str,
    shabad_id: str = "",
) -> dict[str, Any]:
    recording = _recording_by_id(recording_manifest_path, recording_id)
    label_path = _recording_label_path(recording_manifest_path, recording)
    write_line_label_rows(reset_label_rows(), label_path)
    return _labeler_state(
        identifier,
        canonical_index,
        recording_manifest_path,
        recording_id=recording_id,
        shabad_id=shabad_id,
    )


def _caption_review(
    identifier: Phase1Identifier,
    canonical_index: CanonicalGurmukhiIndex,
    recording_manifest_path: Path,
    *,
    recording_id: str,
    proposal_id: str,
    action: str,
    corrected_line_id: str = "",
    note: str = "",
) -> dict[str, Any]:
    recording = _recording_by_id(recording_manifest_path, recording_id)
    normalized_action = action.strip().casefold()
    if normalized_action not in {"accept", "correct", "reject", "uncertain", "unreview"}:
        raise KhojiServerError("Review action must be accept, correct, reject, uncertain, or unreview")

    teacher = _caption_teacher_payload(
        recording_manifest_path,
        recording,
        canonical_index=canonical_index,
        phrase_review=True,
        include_tokens=False,
        proposal_limit=50000,
    )
    proposal = next(
        (
            candidate
            for candidate in teacher.get("proposals", [])
            if candidate.get("proposal_id") == proposal_id
        ),
        None,
    )
    if proposal is None:
        raise KhojiServerError(f"Unknown caption proposal_id: {proposal_id}")

    if normalized_action == "correct" and not corrected_line_id:
        raise KhojiServerError("Corrected caption reviews require corrected_line_id")
    if corrected_line_id and corrected_line_id not in canonical_index.by_line_id:
        raise KhojiServerError(f"Unknown corrected_line_id: {corrected_line_id}")

    corrected_line = None
    if corrected_line_id:
        corrected_shabad = identifier.shabad_for_line_id(corrected_line_id)
        corrected_model_line = next(
            line for line in corrected_shabad.lines if line.line_id == corrected_line_id
        )
        corrected_line = _label_line_payload(
            corrected_model_line,
            canonical_index.by_line_id.get(corrected_line_id),
        )
    event = {
        "review_id": f"{recording.recording_id}:{proposal_id}:{_utc_now_compact()}",
        "created_at": _utc_now_iso(),
        "recording_id": recording.recording_id,
        "proposal_id": proposal_id,
        "action": normalized_action,
        "note": note,
        "video_id": proposal.get("video_id", ""),
        "proposal_status": proposal.get("status", ""),
        "proposal_review_tier": proposal.get("review_tier", ""),
        "proposal_start_ms": proposal.get("token_start_ms", 0),
        "proposal_end_ms": proposal.get("token_end_ms", 0),
        "candidate_shabad_id": proposal.get("candidate_shabad_id", ""),
        "candidate_line_id": proposal.get("candidate_line_id", ""),
        "candidate_word_start_index": proposal.get("word_start_index"),
        "candidate_word_end_index": proposal.get("word_end_index"),
        "raw_caption_words": proposal.get("raw_caption_words", []),
        "canonical_words": proposal.get("canonical_words", []),
        "corrected_line_id": corrected_line_id,
        "corrected_shabad_id": corrected_line["shabad_id"] if corrected_line else "",
        "corrected_line_text": corrected_line["text"] if corrected_line else "",
    }
    review_path = _caption_review_path(recording_manifest_path, recording)
    _append_jsonl(event, review_path)
    reviews = _load_caption_reviews(review_path)
    return {
        "ok": True,
        "event": event,
        "review_path": str(review_path),
        "review_status_by_proposal": _review_status_by_proposal(reviews),
        "review_counts": _review_counts(reviews),
    }


def _proposal_audio_clip(
    recording_manifest_path: Path,
    canonical_index: CanonicalGurmukhiIndex,
    *,
    recording_id: str,
    proposal_id: str,
    pad_before_ms: int = 1500,
    pad_after_ms: int = 3000,
) -> bytes:
    if not proposal_id:
        raise KhojiServerError("proposal_id is required")
    recording = _recording_by_id(recording_manifest_path, recording_id)
    teacher = _caption_teacher_payload(
        recording_manifest_path,
        recording,
        canonical_index=canonical_index,
        phrase_review=True,
        include_tokens=False,
        include_summary=False,
        proposal_limit=200000,
        review_mode="all",
    )
    proposal = next(
        (
            candidate
            for candidate in teacher.get("proposals", [])
            if str(candidate.get("proposal_id", "")) == proposal_id
        ),
        None,
    )
    if proposal is None:
        raise KhojiServerError(f"Unknown caption proposal_id: {proposal_id}")

    token_start_ms = _proposal_time_ms(proposal, "token_start_ms", default=0)
    token_end_ms = _proposal_time_ms(proposal, "token_end_ms", default=token_start_ms + 2500)
    if token_end_ms <= token_start_ms:
        token_end_ms = token_start_ms + 2500

    clip_start_ms = max(0, token_start_ms - pad_before_ms)
    clip_end_ms = token_end_ms + pad_after_ms
    duration_s = max(1.0, min((clip_end_ms - clip_start_ms) / 1000, 45.0))
    return _extract_audio_clip_file(
        _recording_audio_path(recording_manifest_path, recording),
        start_s=clip_start_ms / 1000,
        duration_s=duration_s,
    )


def _proposal_time_ms(proposal: dict[str, Any], key: str, *, default: int) -> int:
    try:
        return max(0, int(proposal.get(key, default)))
    except (TypeError, ValueError):
        return default


def _extract_audio_clip_file(audio_path: Path, *, start_s: float, duration_s: float) -> bytes:
    if not audio_path.exists() or not audio_path.is_file():
        raise KhojiServerError(f"Audio file not found: {audio_path}")
    command = [
        "ffmpeg",
        "-hide_banner",
        "-loglevel",
        "error",
        "-ss",
        f"{start_s:.3f}",
        "-t",
        f"{duration_s:.3f}",
        "-i",
        str(audio_path),
        "-vn",
        "-ac",
        "1",
        "-ar",
        "44100",
        "-b:a",
        "96k",
        "-f",
        "mp3",
        "pipe:1",
    ]
    try:
        completed = subprocess.run(
            command,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            check=False,
        )
    except FileNotFoundError as exc:
        raise RuntimeError("ffmpeg is required for proposal audio clips") from exc
    if completed.returncode != 0:
        error = completed.stderr.decode("utf-8", errors="replace").strip()
        raise ValueError(f"ffmpeg could not create proposal audio clip: {error}")
    if not completed.stdout:
        raise ValueError("ffmpeg returned an empty proposal audio clip")
    return completed.stdout


def _recording_by_id(
    recording_manifest_path: Path,
    recording_id: str,
) -> RecordingLabel:
    recordings = load_recording_manifest(recording_manifest_path)
    if not recordings:
        raise KhojiServerError(f"No recording manifest found at {recording_manifest_path}")
    if not recording_id:
        return recordings[0]
    for recording in recordings:
        if recording.recording_id == recording_id:
            return recording
    raise KhojiServerError(f"Unknown recording_id: {recording_id}")


def _mobile_review_recording(
    recording_manifest_path: Path,
    recording_id: str,
) -> RecordingLabel:
    if recording_id:
        return _recording_by_id(recording_manifest_path, recording_id)
    recordings = load_recording_manifest(recording_manifest_path)
    if not recordings:
        raise KhojiServerError(f"No recording manifest found at {recording_manifest_path}")
    for recording in recordings:
        notes = _parse_recording_notes(recording.notes)
        if _is_sgpc_caption_teacher_recording(recording) and _caption_teacher_has_proposals(
            recording_manifest_path,
            notes,
        ):
            return recording
    for recording in recordings:
        notes = _parse_recording_notes(recording.notes)
        if _has_caption_teacher(notes) and _caption_teacher_has_proposals(
            recording_manifest_path,
            notes,
        ):
            return recording
    for recording in recordings:
        if _has_caption_teacher(_parse_recording_notes(recording.notes)):
            return recording
    return recordings[0]


def _recording_audio_path(
    recording_manifest_path: Path,
    recording: RecordingLabel,
) -> Path:
    audio_path = Path(recording.audio_path)
    if audio_path.is_absolute():
        return audio_path
    return (recording_manifest_path.parent / audio_path).resolve()


def _recording_label_path(
    recording_manifest_path: Path,
    recording: RecordingLabel,
) -> Path:
    if recording.line_labels_path:
        label_path = Path(recording.line_labels_path)
        if label_path.is_absolute():
            return label_path
        return (recording_manifest_path.parent / label_path).resolve()
    return (recording_manifest_path.parent / f"{recording.recording_id}.line_labels.tsv").resolve()


def _recording_list_payload(
    identifier: Phase1Identifier,
    recording_manifest_path: Path,
) -> list[dict[str, Any]]:
    return [
        _recording_item_payload(identifier, recording_manifest_path, recording)
        for recording in load_recording_manifest(recording_manifest_path)
    ]


def _mobile_recording_list_payload(
    identifier: Phase1Identifier,
    recording_manifest_path: Path,
) -> list[dict[str, Any]]:
    recordings = load_recording_manifest(recording_manifest_path)
    caption_teacher_recordings = [
        recording
        for recording in recordings
        if _has_caption_teacher(_parse_recording_notes(recording.notes))
    ]
    selected = caption_teacher_recordings or recordings
    selected = sorted(
        selected,
        key=lambda recording: (
            0 if _is_sgpc_caption_teacher_recording(recording) else 1,
            recording.recording_id,
        ),
    )
    return [
        _recording_item_payload(identifier, recording_manifest_path, recording)
        for recording in selected
    ]


def _recording_item_payload(
    identifier: Phase1Identifier,
    recording_manifest_path: Path,
    recording: RecordingLabel,
) -> dict[str, Any]:
    notes = _parse_recording_notes(recording.notes)
    shabad_id = recording.shabad_id or _caption_teacher_shabad_id(recording_manifest_path, recording)
    shabad = identifier.shabad_by_id(shabad_id) if shabad_id else None
    source_collection = _recording_source_collection(recording)
    source_context = _recording_source_context(recording)
    return {
        "recording_id": recording.recording_id,
        "shabad_id": shabad_id,
        "shabad_title": shabad.title if shabad else "",
        "raag": shabad.raag if shabad else "",
        "ang": shabad.ang if shabad else None,
        "duration_ms": recording.duration_ms,
        "source": recording.source,
        "source_collection": source_collection,
        "content_kind": str(notes.get("content_kind") or source_context.get("content_kind") or ""),
        "source_decision": str(
            notes.get("source_decision")
            or source_context.get("source_decision")
            or ""
        ),
        "title": str(notes.get("title", "")),
        "upload_date": str(notes.get("upload_date") or source_context.get("upload_date") or ""),
        "split": recording.split,
        "clip_id": str(notes.get("clip_id", "")),
        "video_id": str(notes.get("video_id", "")),
        "raw_text": str(notes.get("raw_text", "")),
        "has_caption_teacher": _has_caption_teacher(notes),
    }


def _recording_source_context(recording: RecordingLabel) -> dict[str, Any]:
    notes = _parse_recording_notes(recording.notes)
    source_context = notes.get("source_context", {})
    return source_context if isinstance(source_context, dict) else {}


def _recording_source_collection(recording: RecordingLabel) -> str:
    notes = _parse_recording_notes(recording.notes)
    source_context = _recording_source_context(recording)
    return str(notes.get("source_collection") or source_context.get("source_collection") or "")


def _is_sgpc_caption_teacher_recording(recording: RecordingLabel) -> bool:
    notes = _parse_recording_notes(recording.notes)
    return _has_caption_teacher(notes) and _recording_source_collection(recording) == SGPC_SOURCE_COLLECTION


def _parse_recording_notes(notes: str) -> dict[str, Any]:
    if not notes:
        return {}
    try:
        parsed = json.loads(notes)
    except json.JSONDecodeError:
        return {}
    return parsed if isinstance(parsed, dict) else {}


def _has_caption_teacher(notes: dict[str, Any]) -> bool:
    return (
        notes.get("source_type") == YOUTUBE_CAPTION_TEACHER_SOURCE
        or bool(notes.get("caption_teacher_dir"))
        or bool(notes.get("canonical_alignment_proposals_path"))
    )


def _caption_teacher_shabad_id(
    recording_manifest_path: Path,
    recording: RecordingLabel,
) -> str:
    notes = _parse_recording_notes(recording.notes)
    shabad_id = str(
        notes.get("dominant_shabad_id")
        or notes.get("inferred_shabad_id")
        or ""
    )
    if shabad_id:
        return shabad_id
    if not _has_caption_teacher(notes):
        return ""
    summary_path = _resolve_manifest_relative(
        recording_manifest_path,
        str(notes.get("summary_path", "")),
        fallback=_caption_teacher_fallback_path(recording_manifest_path, notes, "summary.json"),
    )
    summary = _load_json_payload(summary_path)
    return str(summary.get("dominant_shabad_id") or "")


def _caption_teacher_has_proposals(
    recording_manifest_path: Path,
    notes: dict[str, Any],
) -> bool:
    proposal_path = _resolve_manifest_relative(
        recording_manifest_path,
        str(notes.get("canonical_alignment_proposals_path", "")),
        fallback=_caption_teacher_fallback_path(
            recording_manifest_path,
            notes,
            "canonical_alignment_proposals.jsonl",
        ),
    )
    return proposal_path.exists() and proposal_path.is_file() and proposal_path.stat().st_size > 0


def _caption_teacher_payload(
    recording_manifest_path: Path,
    recording: RecordingLabel,
    *,
    canonical_index: CanonicalGurmukhiIndex | None = None,
    phrase_review: bool = False,
    include_tokens: bool = True,
    proposal_limit: int = 12000,
    proposal_offset: int = 0,
    review_mode: str = "all",
    include_summary: bool = True,
) -> dict[str, Any]:
    notes = _parse_recording_notes(recording.notes)
    if not _has_caption_teacher(notes):
        return {"available": False}

    token_path = _resolve_manifest_relative(
        recording_manifest_path,
        str(notes.get("caption_tokens_path", "")),
        fallback=_caption_teacher_fallback_path(
            recording_manifest_path,
            notes,
            "caption_tokens.jsonl",
        ),
    )
    proposal_path = _resolve_manifest_relative(
        recording_manifest_path,
        str(notes.get("canonical_alignment_proposals_path", "")),
        fallback=_caption_teacher_fallback_path(
            recording_manifest_path,
            notes,
            "canonical_alignment_proposals.jsonl",
        ),
    )
    summary_path = _resolve_manifest_relative(
        recording_manifest_path,
        str(notes.get("summary_path", "")),
        fallback=_caption_teacher_fallback_path(recording_manifest_path, notes, "summary.json"),
    )
    raw_tokens = _load_jsonl_payload(token_path, limit=200000) if include_tokens or phrase_review else []
    tokens = raw_tokens[:12000] if include_tokens else []
    file_proposals = _load_jsonl_payload(proposal_path, limit=200000)
    phrase_proposals = []
    if phrase_review and canonical_index is not None:
        phrase_path = proposal_path.with_name("caption_phrase_proposals.v4.jsonl")
        phrase_proposals = _load_or_build_caption_phrase_review_proposals(
            raw_tokens,
            canonical_index,
            phrase_path=phrase_path,
            token_path=token_path,
        )
    all_proposals = phrase_proposals or file_proposals
    summary = _load_json_payload(summary_path)
    review_path = _caption_review_path(recording_manifest_path, recording)
    reviews = _load_caption_reviews(review_path)
    review_status_by_proposal = _review_status_by_proposal(reviews)
    reviewable_proposals = [
        proposal for proposal in all_proposals if proposal_is_reviewable(proposal)
    ]
    normalized_review_mode = "unreviewed" if review_mode == "unreviewed" else "all"
    if normalized_review_mode == "unreviewed":
        filtered_proposals = [
            proposal
            for proposal in reviewable_proposals
            if str(proposal.get("proposal_id", "")) not in review_status_by_proposal
        ]
    else:
        filtered_proposals = reviewable_proposals
    page_limit = max(1, proposal_limit)
    page_offset = _proposal_page_offset(
        requested_offset=proposal_offset,
        total=len(filtered_proposals),
        page_limit=page_limit,
    )
    proposals = filtered_proposals[page_offset : page_offset + page_limit]
    dominant_shabad_id = str(
        summary.get("dominant_shabad_id")
        or notes.get("dominant_shabad_id")
        or notes.get("inferred_shabad_id")
        or ""
    )
    return {
        "available": bool(tokens or proposals),
        "source_type": str(notes.get("source_type", YOUTUBE_CAPTION_TEACHER_SOURCE)),
        "source_collection": str(notes.get("source_collection", "")),
        "content_kind": str(notes.get("content_kind", "")),
        "video_id": str(notes.get("video_id", "")),
        "title": str(notes.get("title", "")),
        "url": str(notes.get("url", "")),
        "artifact_dir": str(notes.get("caption_teacher_dir", "")),
        "dominant_shabad_id": dominant_shabad_id,
        "shabad_vote_counts": summary.get("shabad_vote_counts", {}),
        "tokens": [_caption_token_payload(row) for row in tokens],
        "proposals": [_caption_proposal_payload(row) for row in proposals],
        "proposal_page": {
            "review_mode": normalized_review_mode,
            "offset": page_offset,
            "limit": page_limit,
            "returned": len(proposals),
            "total": len(filtered_proposals),
            "reviewable_total": len(reviewable_proposals),
            "unreviewed_total": sum(
                1
                for proposal in reviewable_proposals
                if str(proposal.get("proposal_id", "")) not in review_status_by_proposal
            ),
            "has_more": page_offset + page_limit < len(filtered_proposals),
        },
        "review_path": str(review_path),
        "reviews": reviews,
        "review_status_by_proposal": review_status_by_proposal,
        "review_counts": _review_counts(reviews),
        "summary": summary if include_summary else {},
    }


def _load_or_build_caption_phrase_review_proposals(
    token_rows: list[dict[str, Any]],
    canonical_index: CanonicalGurmukhiIndex,
    *,
    phrase_path: Path,
    token_path: Path,
) -> list[dict[str, Any]]:
    cache_key = _phrase_proposal_cache_key(phrase_path)
    cached = _PHRASE_PROPOSAL_CACHE.get(cache_key)
    if cached is not None:
        return cached
    if phrase_path.exists() and phrase_path.is_file():
        proposals = _load_jsonl_payload(phrase_path, limit=200000)
        _PHRASE_PROPOSAL_CACHE[cache_key] = proposals
        return proposals
    proposals = _caption_phrase_review_proposals(token_rows, canonical_index)
    if token_path.exists():
        _write_jsonl_payload(proposals, phrase_path)
        _PHRASE_PROPOSAL_CACHE[_phrase_proposal_cache_key(phrase_path)] = proposals
    return proposals


def _phrase_proposal_cache_key(path: Path) -> tuple[str, int, int]:
    if not path.exists():
        return (str(path.resolve()), 0, 0)
    stat = path.stat()
    return (str(path.resolve()), int(stat.st_mtime_ns), int(stat.st_size))


def _write_jsonl_payload(rows: list[dict[str, Any]], path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as output:
        for row in rows:
            output.write(json.dumps(row, ensure_ascii=False, separators=(",", ":")))
            output.write("\n")


def _caption_phrase_review_proposals(
    token_rows: list[dict[str, Any]],
    canonical_index: CanonicalGurmukhiIndex,
) -> list[dict[str, Any]]:
    record_index = _caption_phrase_record_index(canonical_index.records)
    groups: dict[tuple[str, int, str], list[dict[str, Any]]] = {}
    for row in token_rows:
        language = str(row.get("language", ""))
        event_index = _int_value(row.get("event_index"))
        event_text = str(row.get("event_text", ""))
        key = (language, event_index, event_text)
        groups.setdefault(key, []).append(row)

    proposals: list[dict[str, Any]] = []
    for (language, event_index, event_text), rows in groups.items():
        sorted_rows = sorted(rows, key=lambda row: (_int_value(row.get("start_ms")), _int_value(row.get("token_index"))))
        raw_text = sanitize_caption_text(event_text)
        if not raw_text:
            raw_text = sanitize_caption_text(" ".join(str(row.get("token_text", "")) for row in sorted_rows))
        raw_words = [
            word
            for word in split_caption_words(raw_text)
            if normalize_caption_word(word)
        ]
        normalized_words = [
            normalize_caption_word(word)
            for word in raw_words
            if normalize_caption_word(word)
        ]
        if len(normalized_words) < 2 or _caption_phrase_is_noise(normalized_words):
            continue
        matched_rows = sorted_rows[: max(1, min(len(sorted_rows), len(normalized_words)))]
        candidate_records = _caption_phrase_candidate_records(normalized_words, record_index)
        ranked_candidates = _rank_caption_phrase_lines(
            normalized_words,
            candidate_records,
            limit=8,
            loose_words_by_line_id=record_index.get("loose_words_by_line_id"),
        )
        if not ranked_candidates:
            continue
        record, confidence = ranked_candidates[0]
        word_start, word_end = _caption_phrase_best_word_span(
            normalized_words,
            record.word_units,
        )
        video_id = str(sorted_rows[0].get("video_id", "")) if sorted_rows else ""
        proposal_id = f"{video_id}:phrase:{language}:{event_index:06d}"
        proposals.append(
            {
                "proposal_id": proposal_id,
                "source_type": YOUTUBE_CAPTION_TEACHER_SOURCE,
                "video_id": video_id,
                "caption_language": language,
                "status": "phrase_match",
                "token_start_index": _int_value(matched_rows[0].get("token_index")),
                "token_end_index": _int_value(matched_rows[-1].get("token_index")) + 1,
                "token_start_ms": _int_value(matched_rows[0].get("start_ms")),
                "token_end_ms": _int_value(matched_rows[-1].get("end_ms")),
                "source_token_ids": [str(row.get("token_id", "")) for row in matched_rows],
                "raw_caption_words": raw_words,
                "normalized_caption_words": normalized_words,
                "candidate_shabad_id": record.shabad_id,
                "candidate_line_id": record.line_id,
                "line_order": record.line_order,
                "word_start_index": word_start,
                "word_end_index": word_end,
                "confidence": round(confidence, 4),
                "global_confidence": round(confidence, 4),
                "context_bonus": 0.0,
                "context_shabad_id": "",
                "alignment_reason": "caption_event_global_phrase_match",
                "canonical_words": list(record.word_units[word_start:word_end]),
                "candidate_options": [
                    _caption_phrase_option_payload(
                        candidate_record,
                        candidate_confidence,
                        normalized_words=normalized_words,
                    )
                    for candidate_record, candidate_confidence in ranked_candidates
                ],
                "review_tier": "review_only",
                "training_candidate": False,
            }
        )
    smoothed = _apply_soft_caption_phrase_context(proposals, canonical_index.records)
    return sorted(
        smoothed,
        key=lambda proposal: (
            _int_value(proposal.get("token_start_ms")),
            str(proposal.get("caption_language", "")),
            _int_value(proposal.get("token_start_index")),
        ),
    )


def _caption_phrase_is_noise(normalized_words: list[str]) -> bool:
    noise_words = {"ਗੀਤ", "ਗਾਉਣਾ", "ਸੰਗੀਤ", "ਧੁਨ"}
    return len(normalized_words) <= 3 and set(normalized_words).issubset(noise_words)


def _apply_soft_caption_phrase_context(
    proposals: list[dict[str, Any]],
    records: list[GurmukhiUnitRecord],
) -> list[dict[str, Any]]:
    if not proposals:
        return []
    records_by_line_id = {record.line_id: record for record in records}
    ordered = sorted(proposals, key=lambda proposal: _int_value(proposal.get("token_start_ms")))
    smoothed: list[dict[str, Any]] = []
    for proposal in ordered:
        start_ms = _int_value(proposal.get("token_start_ms"))
        nearby = [
            candidate
            for candidate in ordered
            if candidate is not proposal
            and abs(_int_value(candidate.get("token_start_ms")) - start_ms) <= 45000
        ]
        counts = Counter(
            str(candidate.get("candidate_shabad_id", ""))
            for candidate in nearby
            if candidate.get("candidate_shabad_id")
        )
        options = _caption_phrase_proposal_options(proposal, records_by_line_id)
        if not options:
            smoothed.append(proposal)
            continue
        context_shabad_id = ""
        context_count = 0
        if counts:
            context_shabad_id, context_count = counts.most_common(1)[0]
        context_total = sum(counts.values())
        scored_options = []
        for option in options:
            bonus = _caption_phrase_context_bonus(
                option["record"].shabad_id,
                context_shabad_id,
                context_count=context_count,
                context_total=context_total,
            )
            scored_options.append(
                {
                    **option,
                    "context_bonus": bonus,
                    "adjusted_confidence": min(1.0, option["global_confidence"] + bonus),
                }
            )
        current = scored_options[0]
        selected = max(
            scored_options,
            key=lambda item: (
                item["adjusted_confidence"],
                item["global_confidence"],
                -len(item["record"].word_units),
            ),
        )
        selected_by_context = (
            selected["record"].line_id != current["record"].line_id
            and selected["adjusted_confidence"] >= current["adjusted_confidence"] + 0.025
            and selected["global_confidence"] >= current["global_confidence"] - 0.08
        )
        if not selected_by_context:
            selected = current
        record = selected["record"]
        replacement = dict(proposal)
        reason = str(replacement.get("alignment_reason", ""))
        if selected["context_bonus"] > 0:
            reason = f"{reason}+soft_local_context" if reason else "soft_local_context"
        if selected_by_context:
            reason = f"{reason}+context_candidate_switch"
        normalized_words = _string_list(replacement.get("normalized_caption_words"))
        word_start, word_end = _caption_phrase_best_word_span(
            normalized_words,
            record.word_units,
        )
        replacement.update(
            {
                "candidate_shabad_id": record.shabad_id,
                "candidate_line_id": record.line_id,
                "line_order": record.line_order,
                "word_start_index": word_start,
                "word_end_index": word_end,
                "confidence": round(selected["adjusted_confidence"], 4),
                "global_confidence": round(selected["global_confidence"], 4),
                "context_bonus": round(selected["context_bonus"], 4),
                "context_shabad_id": context_shabad_id,
                "alignment_reason": reason,
                "canonical_words": list(record.word_units[word_start:word_end]),
                "candidate_options": [
                    {
                        **_caption_phrase_option_payload(
                            option["record"],
                            option["global_confidence"],
                            normalized_words=normalized_words,
                        ),
                        "context_bonus": round(option["context_bonus"], 4),
                        "adjusted_confidence": round(option["adjusted_confidence"], 4),
                    }
                    for option in scored_options
                ],
            }
        )
        smoothed.append(replacement)
    return smoothed


def _caption_phrase_context_bonus(
    shabad_id: str,
    context_shabad_id: str,
    *,
    context_count: int,
    context_total: int,
) -> float:
    if not shabad_id or shabad_id != context_shabad_id or context_count < 3 or context_total <= 0:
        return 0.0
    support = min(1.0, context_count / max(5, context_total))
    return 0.06 * support


def _caption_phrase_proposal_options(
    proposal: dict[str, Any],
    records_by_line_id: dict[str, GurmukhiUnitRecord],
) -> list[dict[str, Any]]:
    options: list[dict[str, Any]] = []
    raw_options = proposal.get("candidate_options")
    if isinstance(raw_options, list):
        seen_line_ids: set[str] = set()
        for item in raw_options:
            if not isinstance(item, dict):
                continue
            line_id = str(item.get("line_id", ""))
            if not line_id or line_id in seen_line_ids:
                continue
            record = records_by_line_id.get(line_id)
            if record is None:
                continue
            seen_line_ids.add(line_id)
            options.append(
                {
                    "record": record,
                    "global_confidence": _float_value(item.get("global_confidence")),
                }
            )
    if options:
        return options
    line_id = str(proposal.get("candidate_line_id", ""))
    record = records_by_line_id.get(line_id)
    if record is None:
        return []
    return [
        {
            "record": record,
            "global_confidence": _float_value(
                proposal.get("global_confidence", proposal.get("confidence"))
            ),
        }
    ]


def _caption_phrase_record_index(
    records: list[GurmukhiUnitRecord],
) -> dict[str, Any]:
    by_line_id = {record.line_id: record for record in records}
    by_loose_word: dict[str, set[str]] = {}
    loose_words_by_line_id: dict[str, list[str]] = {}
    for record in records:
        line_loose = []
        for word in record.word_units:
            loose_w = _loose_gurmukhi_key(word)
            if loose_w:
                by_loose_word.setdefault(loose_w, set()).add(record.line_id)
                line_loose.append(loose_w)
        loose_words_by_line_id[record.line_id] = line_loose
    return {
        "records": records,
        "by_line_id": by_line_id,
        "by_loose_word": by_loose_word,
        "loose_words_by_line_id": loose_words_by_line_id,
    }


def _caption_phrase_candidate_records(
    normalized_words: list[str],
    record_index: dict[str, Any],
) -> list[GurmukhiUnitRecord]:
    by_line_id: dict[str, GurmukhiUnitRecord] = record_index["by_line_id"]
    by_loose_word: dict[str, set[str]] = record_index["by_loose_word"]
    votes: dict[str, int] = {}
    for word in normalized_words:
        loose_w = _loose_gurmukhi_key(word)
        for line_id in by_loose_word.get(loose_w, set()):
            votes[line_id] = votes.get(line_id, 0) + 1
    if not votes:
        return record_index["records"][:500]
    ranked_line_ids = sorted(
        votes,
        key=lambda line_id: (votes[line_id], -len(by_line_id[line_id].word_units)),
        reverse=True,
    )
    return [by_line_id[line_id] for line_id in ranked_line_ids[:500]]


def _caption_phrase_option_payload(
    record: GurmukhiUnitRecord,
    global_confidence: float,
    *,
    normalized_words: list[str] | None = None,
) -> dict[str, Any]:
    word_start, word_end = _caption_phrase_best_word_span(
        normalized_words or [],
        record.word_units,
    )
    return {
        "shabad_id": record.shabad_id,
        "line_id": record.line_id,
        "line_order": record.line_order,
        "word_start_index": word_start,
        "word_end_index": word_end,
        "global_confidence": round(global_confidence, 4),
        "canonical_words": list(record.word_units[word_start:word_end]),
    }


def _caption_phrase_best_word_span(
    normalized_words: list[str],
    line_words: list[str],
) -> tuple[int, int]:
    if not line_words:
        return (0, 0)
    if not normalized_words:
        return (0, len(line_words))
    
    query_loose = [_loose_gurmukhi_key(w) for w in normalized_words if _loose_gurmukhi_key(w)]
    line_loose = [_loose_gurmukhi_key(w) for w in line_words]
    
    if not query_loose:
        return (0, len(line_words))
        
    query_text = "".join(query_loose)
    query_len = len(query_loose)
    min_size = max(1, min(len(line_words), query_len - 1))
    max_size = min(len(line_words), query_len + 2)
    best_start = 0
    best_end = min(len(line_words), max(1, query_len))
    best_score = -1.0
    
    for start in range(len(line_words)):
        for end in range(start + min_size, min(len(line_words), start + max_size) + 1):
            span_words = line_loose[start:end]
            span_text = "".join(span_words)
            char_score = SequenceMatcher(None, query_text, span_text).ratio()
            
            matched = sum(1 for qw in query_loose if qw in span_words)
            word_score = matched / query_len
            
            length_penalty = abs((end - start) - query_len) * 0.025
            score = (0.62 * char_score) + (0.38 * word_score) - length_penalty
            if score > best_score:
                best_score = score
                best_start = start
                best_end = end
    return (best_start, best_end)


def _rank_caption_phrase_lines(
    normalized_words: list[str],
    records: list[GurmukhiUnitRecord],
    *,
    limit: int,
    loose_words_by_line_id: dict[str, list[str]] | None = None,
) -> list[tuple[GurmukhiUnitRecord, float]]:
    if not normalized_words:
        return []
    query_text = "".join(normalized_words)
    query_loose = [_loose_gurmukhi_key(w) for w in normalized_words if _loose_gurmukhi_key(w)]
    
    # 1. Fast word-level screening of all candidates
    pre_scored = []
    for record in records:
        if not record.word_units:
            continue
        if loose_words_by_line_id is not None:
            line_loose = loose_words_by_line_id.get(record.line_id, [])
        else:
            line_loose = [_loose_gurmukhi_key(w) for w in record.word_units if _loose_gurmukhi_key(w)]
        word_score = _caption_phrase_word_score(query_loose, line_loose)
        pre_scored.append((word_score, record))
        
    # 2. Sort and select top candidates for detailed sub-span alignment
    pre_scored.sort(key=lambda item: item[0], reverse=True)
    top_candidates = pre_scored[:25]
    
    # 3. Detailed alignment scoring on top candidates
    scored: list[tuple[float, float, GurmukhiUnitRecord]] = []
    for word_score, record in top_candidates:
        word_start, word_end = _caption_phrase_best_word_span(
            normalized_words,
            record.word_units,
        )
        span_text = "".join(record.word_units[word_start:word_end])
        char_score = SequenceMatcher(None, query_text, span_text).ratio()
        confidence = (0.58 * char_score) + (0.42 * word_score)
        if confidence >= 0.58:
            scored.append((confidence, word_score, record))
            
    scored.sort(
        key=lambda item: (
            item[0],
            item[1],
            -len(item[2].word_units),
        ),
        reverse=True,
    )
    return [(record, confidence) for confidence, _word_score, record in scored[:limit]]


def _best_caption_phrase_line(
    normalized_words: list[str],
    records: list[GurmukhiUnitRecord],
) -> tuple[GurmukhiUnitRecord, float] | None:
    ranked = _rank_caption_phrase_lines(normalized_words, records, limit=1)
    return ranked[0] if ranked else None


def _caption_phrase_word_score(
    query_loose: list[str],
    line_loose: list[str],
) -> float:
    if not query_loose or not line_loose:
        return 0.0
    matched = 0.0
    for word_loose in query_loose:
        best = max(SequenceMatcher(None, word_loose, lw).ratio() for lw in line_loose)
        if best >= 0.92:
            matched += 1.0
        elif best >= 0.72:
            matched += 0.75
        elif best >= 0.55:
            matched += 0.35
    return matched / len(query_loose)


def _caption_review_path(
    recording_manifest_path: Path,
    recording: RecordingLabel,
) -> Path:
    return (recording_manifest_path.parent / f"{recording.recording_id}.caption_reviews.jsonl").resolve()


def _load_caption_reviews(path: Path) -> list[dict[str, Any]]:
    return _load_jsonl_payload(path, limit=200000)


def _review_status_by_proposal(reviews: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    latest: dict[str, dict[str, Any]] = {}
    for review in reviews:
        proposal_id = str(review.get("proposal_id", ""))
        if not proposal_id:
            continue
        if str(review.get("action", "")) == "unreview":
            latest.pop(proposal_id, None)
            continue
        latest[proposal_id] = review
    return latest


def _review_counts(reviews: list[dict[str, Any]]) -> dict[str, int]:
    latest = _review_status_by_proposal(reviews)
    counts: dict[str, int] = {}
    for review in latest.values():
        action = str(review.get("action", "unknown")) or "unknown"
        counts[action] = counts.get(action, 0) + 1
    return dict(sorted(counts.items()))


def _append_jsonl(row: dict[str, Any], path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as output:
        output.write(json.dumps(row, ensure_ascii=False, separators=(",", ":")))
        output.write("\n")


def _utc_now_iso() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds").replace("+00:00", "Z")


def _utc_now_compact() -> str:
    return datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")


def _caption_teacher_fallback_path(
    recording_manifest_path: Path,
    notes: dict[str, Any],
    filename: str,
) -> Path | None:
    artifact_dir = str(notes.get("caption_teacher_dir", ""))
    if not artifact_dir:
        return None
    return _resolve_manifest_relative(recording_manifest_path, artifact_dir) / filename


def _resolve_manifest_relative(
    recording_manifest_path: Path,
    raw_path: str,
    *,
    fallback: Path | None = None,
) -> Path:
    if raw_path:
        path = Path(raw_path)
        if path.is_absolute():
            return path
        return (recording_manifest_path.parent / path).resolve()
    if fallback is not None:
        return fallback
    return recording_manifest_path.parent / "__missing__"


def _load_jsonl_payload(path: Path, *, limit: int) -> list[dict[str, Any]]:
    if not path.exists() or not path.is_file():
        return []
    rows: list[dict[str, Any]] = []
    for raw_line in path.read_text(encoding="utf-8").splitlines():
        if len(rows) >= limit:
            break
        line = raw_line.strip()
        if not line:
            continue
        try:
            row = json.loads(line)
        except json.JSONDecodeError:
            continue
        if isinstance(row, dict):
            rows.append(row)
    return rows


def _load_json_payload(path: Path) -> dict[str, Any]:
    if not path.exists() or not path.is_file():
        return {}
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        return {}
    return payload if isinstance(payload, dict) else {}


def _caption_token_payload(row: dict[str, Any]) -> dict[str, Any]:
    return {
        "token_id": str(row.get("token_id", "")),
        "video_id": str(row.get("video_id", "")),
        "language": str(row.get("language", "")),
        "token_text": str(row.get("token_text", "")),
        "normalized_text": str(row.get("normalized_text", "")),
        "start_ms": _int_value(row.get("start_ms")),
        "end_ms": _int_value(row.get("end_ms")),
    }


def _caption_proposal_payload(row: dict[str, Any]) -> dict[str, Any]:
    return {
        "proposal_id": str(row.get("proposal_id", "")),
        "source_type": str(row.get("source_type", "")),
        "video_id": str(row.get("video_id", "")),
        "caption_language": str(row.get("caption_language", "")),
        "status": str(row.get("status", "")),
        "token_start_index": _int_value(row.get("token_start_index")),
        "token_end_index": _int_value(row.get("token_end_index")),
        "token_start_ms": _int_value(row.get("token_start_ms")),
        "token_end_ms": _int_value(row.get("token_end_ms")),
        "source_token_ids": _string_list(row.get("source_token_ids")),
        "raw_caption_words": _string_list(row.get("raw_caption_words")),
        "normalized_caption_words": _string_list(row.get("normalized_caption_words")),
        "candidate_shabad_id": str(row.get("candidate_shabad_id", "")),
        "candidate_line_id": str(row.get("candidate_line_id", "")),
        "line_order": row.get("line_order"),
        "word_start_index": row.get("word_start_index"),
        "word_end_index": row.get("word_end_index"),
        "confidence": _float_value(row.get("confidence")),
        "global_confidence": _float_value(row.get("global_confidence")),
        "context_bonus": _float_value(row.get("context_bonus")),
        "context_shabad_id": str(row.get("context_shabad_id", "")),
        "alignment_reason": str(row.get("alignment_reason", "")),
        "canonical_words": _string_list(row.get("canonical_words")),
        "candidate_options": row.get("candidate_options", []),
        "review_tier": str(row.get("review_tier", "")),
        "training_candidate": bool(row.get("training_candidate", False)),
    }


def _string_list(value: Any) -> list[str]:
    if not isinstance(value, list):
        return []
    return [str(item) for item in value]


def _int_value(value: Any) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return 0


def _float_value(value: Any) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return 0.0


def _active_labeler_shabad(
    identifier: Phase1Identifier,
    recording_manifest_path: Path,
    recording: RecordingLabel,
    labels: list[dict[str, Any]],
    *,
    preferred_shabad_id: str = "",
):
    if preferred_shabad_id:
        return identifier.shabad_by_id(preferred_shabad_id)
    if labels:
        shabad_id = str(labels[-1].get("shabad_id", ""))
        if shabad_id:
            return identifier.shabad_by_id(shabad_id)
    if recording.shabad_id:
        return identifier.shabad_by_id(recording.shabad_id)
    teacher_shabad_id = _caption_teacher_shabad_id(recording_manifest_path, recording)
    if teacher_shabad_id:
        return identifier.shabad_by_id(teacher_shabad_id)
    return None


def _shabad_navigation_payload(identifier: Phase1Identifier, shabad) -> dict[str, Any]:
    if shabad is None:
        return {
            "current_index": None,
            "total": len(identifier.shabads),
            "previous": None,
            "next": None,
        }
    shabad_ids = [candidate.shabad_id for candidate in identifier.shabads]
    current_index = shabad_ids.index(shabad.shabad_id)
    previous_shabad = identifier.shabads[current_index - 1] if current_index > 0 else None
    next_shabad = (
        identifier.shabads[current_index + 1]
        if current_index < len(identifier.shabads) - 1
        else None
    )
    return {
        "current_index": current_index,
        "total": len(identifier.shabads),
        "previous": _shabad_nav_item(previous_shabad),
        "next": _shabad_nav_item(next_shabad),
    }


def _shabad_nav_item(shabad) -> dict[str, Any] | None:
    if shabad is None:
        return None
    return {
        "shabad_id": shabad.shabad_id,
        "title": shabad.title,
        "ang": shabad.ang,
        "raag": shabad.raag,
        "author": shabad.author,
    }


def _label_shabad_payload(
    shabad,
    canonical_index: CanonicalGurmukhiIndex,
) -> dict[str, Any]:
    return {
        "shabad_id": shabad.shabad_id,
        "title": shabad.title,
        "ang": shabad.ang,
        "raag": shabad.raag,
        "author": shabad.author,
        "lines": [
            _label_line_payload(
                line,
                canonical_index.by_line_id.get(line.line_id),
            )
            for line in shabad.lines
        ],
    }


def _label_line_payload(
    line,
    canonical_line: GurmukhiUnitRecord | None = None,
) -> dict[str, Any]:
    gurmukhi = canonical_line.gurmukhi if canonical_line else line.gurmukhi
    word_units = canonical_line.word_units if canonical_line else []
    return {
        "shabad_id": line.shabad_id,
        "line_id": line.line_id,
        "order": line.order,
        "gurmukhi": gurmukhi,
        "transliteration": line.transliteration,
        "text": gurmukhi or line.transliteration,
        "word_units": word_units,
        "section": line.section,
        "is_refrain": line.is_refrain,
        "punjabi_translation": _translation_for_line(line, "Punjabi"),
        "english_translation": _translation_for_line(line, "English"),
    }


def _label_search_result_payload(
    identifier: Phase1Identifier,
    canonical_index: CanonicalGurmukhiIndex,
    candidate,
) -> dict[str, Any]:
    shabad = identifier.shabad_by_id(candidate.line.shabad_id)
    payload = _label_line_payload(
        candidate.line,
        canonical_index.by_line_id.get(candidate.line.line_id),
    )
    return {
        **payload,
        "score": candidate.score,
        "confidence": candidate.confidence,
        "shabad_id": shabad.shabad_id,
        "shabad_title": shabad.title,
        "ang": shabad.ang,
        "raag": shabad.raag,
        "author": shabad.author,
    }


def _translation_for_line(line, language: str) -> str:
    for translation in line.metadata.get("translations", []):
        if translation.get("language") == language:
            return str(translation.get("text", ""))
    if language == "English":
        return line.english
    return ""


def _parse_top_k(raw: str, *, default: int) -> int:
    try:
        return max(1, min(int(raw), 50))
    except ValueError:
        return default


def _parse_nonnegative_int(raw: str, *, default: int) -> int:
    try:
        return max(0, int(raw))
    except ValueError:
        return default


def _parse_bounded_int(raw: str, *, default: int, minimum: int, maximum: int) -> int:
    try:
        value = int(raw)
    except ValueError:
        return default
    return max(minimum, min(value, maximum))


def _proposal_page_offset(*, requested_offset: int, total: int, page_limit: int) -> int:
    if total <= 0:
        return 0
    offset = max(0, requested_offset)
    if offset < total:
        return offset
    last_page_start = ((total - 1) // page_limit) * page_limit
    return max(0, last_page_start)


def _requested_audio_window(audio_bytes: bytes, fields: dict[str, str]) -> bytes:
    start_s = _optional_float(fields.get("start_s"))
    duration_s = _optional_float(fields.get("duration_s"))
    if start_s is None and duration_s is None:
        return audio_bytes
    return extract_audio_window(audio_bytes, start_s=start_s, duration_s=duration_s)


def _within_shabad_id(fields: dict[str, str]) -> str | None:
    shabad_id = fields.get("within_shabad_id") or fields.get("shabad_id") or ""
    return shabad_id or None


def _optional_float(raw: str | None) -> float | None:
    if raw is None or raw == "":
        return None
    return float(raw)


def _recording_id_from_filename(filename: str) -> str:
    stem = Path(filename).stem or "recording"
    slug = re.sub(r"[^a-zA-Z0-9]+", "_", stem).strip("_").lower() or "recording"
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    return f"{slug}_{timestamp}"


def _safe_suffix(filename: str) -> str:
    suffix = Path(filename).suffix.lower()
    if re.fullmatch(r"\.[a-z0-9]{1,8}", suffix):
        return suffix
    return ".bin"


def _extract_audio_request(body: bytes, content_type: str) -> tuple[bytes, dict[str, str]]:
    if content_type.startswith("application/octet-stream"):
        return body, {}
    if not content_type.startswith("multipart/form-data"):
        raise KhojiServerError("Expected multipart/form-data or application/octet-stream")

    message = BytesParser(policy=policy.default).parsebytes(
        f"Content-Type: {content_type}\r\nMIME-Version: 1.0\r\n\r\n".encode("utf-8")
        + body
    )
    fields: dict[str, str] = {}
    audio_bytes: bytes | None = None
    for part in message.iter_parts():
        disposition = part.get("Content-Disposition", "")
        params = dict(part.get_params(header="content-disposition") or [])
        name = params.get("name")
        if not name or "form-data" not in disposition:
            continue
        payload = part.get_payload(decode=True) or b""
        if name == "audio":
            audio_bytes = payload
            if params.get("filename"):
                fields["_audio_filename"] = str(params["filename"])
        else:
            fields[name] = payload.decode(part.get_content_charset() or "utf-8")
    if audio_bytes is None:
        raise KhojiServerError("No multipart field named 'audio' found")
    return audio_bytes, fields


def _content_type(path: Path) -> str:
    if path.suffix == ".html":
        return "text/html; charset=utf-8"
    if path.suffix == ".css":
        return "text/css; charset=utf-8"
    if path.suffix == ".js":
        return "application/javascript; charset=utf-8"
    if path.suffix == ".mp3":
        return "audio/mpeg"
    if path.suffix == ".wav":
        return "audio/wav"
    if path.suffix == ".webm":
        return "audio/webm"
    return "application/octet-stream"


def _copy_file_to_response(file: Any, output: Any, *, remaining: int) -> None:
    chunk_size = 1024 * 1024
    bytes_left = remaining
    try:
        while bytes_left > 0:
            chunk = file.read(min(chunk_size, bytes_left))
            if not chunk:
                break
            output.write(chunk)
            bytes_left -= len(chunk)
    except (BrokenPipeError, ConnectionResetError):
        pass


def _parse_range_header(range_header: str, file_size: int) -> tuple[int, int] | None:
    if file_size <= 0:
        return None
    match = re.fullmatch(r"bytes=(\d*)-(\d*)", range_header.strip())
    if not match:
        return None
    start_raw, end_raw = match.groups()
    if start_raw == "" and end_raw == "":
        return None
    if start_raw == "":
        suffix_length = int(end_raw)
        if suffix_length <= 0:
            return None
        start = max(file_size - suffix_length, 0)
        end = file_size - 1
        return start, end

    start = int(start_raw)
    end = int(end_raw) if end_raw else file_size - 1
    if start >= file_size or end < start:
        return None
    return start, min(end, file_size - 1)


def _is_relative_to(path: Path, parent: Path) -> bool:
    try:
        path.relative_to(parent)
        return True
    except ValueError:
        return False
