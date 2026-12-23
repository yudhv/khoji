from __future__ import annotations

import json
import re
import subprocess
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Iterable

from .youtube_caption_teacher import parse_youtube_video_id, read_url_queue


SOURCE_COLLECTION = "sgpc_harmandir_sahib"
DEFAULT_CHANNEL_URL = "https://www.youtube.com/@SGPCSriAmritsar/streams"
DEFAULT_URL_FILE = Path("data/sgpc_harmandir_sahib_urls.txt")
DEFAULT_SOURCE_MANIFEST = Path("data/phase1/sgpc_harmandir_sahib/source_manifest.jsonl")

SGPC_UPLOADER_IDS = frozenset({"@SGPCSriAmritsar"})
PUNJABI_CAPTION_LANGUAGES = ("pa-orig", "pa")
KATHA_TITLE_TERMS = (
    "katha",
    "discourse",
    "hukamnama katha",
    "ਕਥਾ",
)
KIRTAN_TITLE_TERMS = (
    "gurbani kirtan",
    "kirtan",
    "ਕੀਰਤਨ",
)
HARMANDIR_TITLE_TERMS = (
    "harmandir sahib",
    "sachkhand sri harmandir sahib",
    "sri harmandir sahib",
    "darbar sahib",
    "ਹਰਿਮੰਦਰ ਸਾਹਿਬ",
)


@dataclass(frozen=True)
class SgpcVideoCandidate:
    url: str
    video_id: str
    title: str
    webpage_url: str
    uploader_id: str
    channel: str
    duration_s: int | None
    duration_string: str
    upload_date: str
    was_live: bool | None
    caption_languages: tuple[str, ...]
    caption_formats: dict[str, tuple[str, ...]]
    decision: str
    content_kind: str
    reasons: tuple[str, ...]

    @property
    def accepted(self) -> bool:
        return self.decision == "accept"

    def to_dict(self) -> dict[str, Any]:
        payload = asdict(self)
        payload["caption_languages"] = list(self.caption_languages)
        payload["caption_formats"] = {
            language: list(formats)
            for language, formats in sorted(self.caption_formats.items())
        }
        payload["reasons"] = list(self.reasons)
        return payload

    def source_context(self) -> dict[str, Any]:
        return {
            "source_collection": SOURCE_COLLECTION,
            "source_channel_url": DEFAULT_CHANNEL_URL,
            "source_channel_handle": "@SGPCSriAmritsar",
            "content_kind": self.content_kind,
            "source_decision": self.decision,
            "source_reasons": list(self.reasons),
            "upload_date": self.upload_date,
            "was_live": self.was_live,
            "uploader_id": self.uploader_id,
            "channel": self.channel,
            "caption_languages": list(self.caption_languages),
            "caption_formats": {
                language: list(formats)
                for language, formats in sorted(self.caption_formats.items())
            },
        }


def queued_sgpc_urls(
    *,
    url_file: str | Path = DEFAULT_URL_FILE,
    extra_urls: Iterable[str] = (),
) -> list[str]:
    urls = [*extra_urls, *read_url_queue(url_file)]
    return list(dict.fromkeys(url for url in urls if url.strip()))


def inspect_sgpc_url(
    url: str,
    *,
    yt_dlp_command: str = "yt-dlp",
) -> SgpcVideoCandidate:
    return candidate_from_video_info(
        url,
        fetch_video_info(url, yt_dlp_command=yt_dlp_command),
    )


def fetch_video_info(
    url: str,
    *,
    yt_dlp_command: str = "yt-dlp",
) -> dict[str, Any]:
    result = _run_command(
        [yt_dlp_command, "--dump-single-json", "--no-playlist", url],
        action="read SGPC YouTube metadata",
    )
    return json.loads(result.stdout)


def discover_channel_urls(
    *,
    channel_url: str = DEFAULT_CHANNEL_URL,
    limit: int = 25,
    yt_dlp_command: str = "yt-dlp",
) -> list[str]:
    if limit <= 0:
        return []
    result = _run_command(
        [
            yt_dlp_command,
            "--dump-single-json",
            "--flat-playlist",
            "--playlist-end",
            str(limit),
            channel_url,
        ],
        action="discover SGPC YouTube channel entries",
    )
    data = json.loads(result.stdout)
    urls: list[str] = []
    for entry in data.get("entries") or []:
        if not isinstance(entry, dict):
            continue
        video_url = _flat_entry_video_url(entry)
        if video_url:
            urls.append(video_url)
    return list(dict.fromkeys(urls))


def _flat_entry_video_url(entry: dict[str, Any]) -> str:
    video_id = str(entry.get("id") or "")
    if re.fullmatch(r"[A-Za-z0-9_-]{6,}", video_id):
        return f"https://www.youtube.com/watch?v={video_id}"

    webpage_url = str(entry.get("webpage_url") or entry.get("url") or "")
    try:
        parsed_video_id = parse_youtube_video_id(webpage_url)
    except ValueError:
        return ""
    return f"https://www.youtube.com/watch?v={parsed_video_id}"


def candidate_from_video_info(url: str, info: dict[str, Any]) -> SgpcVideoCandidate:
    video_id = str(info.get("id") or parse_youtube_video_id(url))
    title = str(info.get("title") or video_id)
    caption_formats = _caption_formats(info)
    caption_languages = tuple(sorted(caption_formats))
    decision, content_kind, reasons = classify_sgpc_video(
        title=title,
        uploader_id=str(info.get("uploader_id") or ""),
        channel=str(info.get("channel") or info.get("uploader") or ""),
        caption_languages=caption_languages,
    )
    return SgpcVideoCandidate(
        url=url,
        video_id=video_id,
        title=title,
        webpage_url=str(info.get("webpage_url") or f"https://www.youtube.com/watch?v={video_id}"),
        uploader_id=str(info.get("uploader_id") or ""),
        channel=str(info.get("channel") or info.get("uploader") or ""),
        duration_s=_optional_int(info.get("duration")),
        duration_string=str(info.get("duration_string") or ""),
        upload_date=str(info.get("upload_date") or ""),
        was_live=_optional_bool(info.get("was_live")),
        caption_languages=caption_languages,
        caption_formats=caption_formats,
        decision=decision,
        content_kind=content_kind,
        reasons=reasons,
    )


def classify_sgpc_video(
    *,
    title: str,
    uploader_id: str,
    channel: str,
    caption_languages: Iterable[str],
) -> tuple[str, str, tuple[str, ...]]:
    normalized_title = _normalize_text(title)
    normalized_channel = _normalize_text(channel)
    reasons: list[str] = []

    is_sgpc_source = (
        uploader_id in SGPC_UPLOADER_IDS
        or "@sgpcsriamritsar" in _normalize_text(uploader_id)
        or "sgpc" in normalized_channel
    )
    if not is_sgpc_source:
        reasons.append("not_sgpc_channel")

    has_punjabi_captions = any(
        language in set(caption_languages)
        for language in PUNJABI_CAPTION_LANGUAGES
    )
    if not has_punjabi_captions:
        reasons.append("missing_punjabi_auto_captions")

    if any(term in normalized_title for term in KATHA_TITLE_TERMS):
        reasons.append("katha_or_discourse_title")
        return "reject", "katha", tuple(reasons)

    has_kirtan_title = any(term in normalized_title for term in KIRTAN_TITLE_TERMS)
    has_harmandir_title = any(term in normalized_title for term in HARMANDIR_TITLE_TERMS)

    if is_sgpc_source and has_punjabi_captions and has_kirtan_title:
        if has_harmandir_title:
            reasons.append("sgpc_harmandir_kirtan_with_punjabi_captions")
        else:
            reasons.append("sgpc_kirtan_with_punjabi_captions")
        return "accept", "kirtan", tuple(reasons)

    if has_kirtan_title and has_punjabi_captions and not reasons:
        reasons.append("kirtan_title_with_punjabi_captions")
        return "review", "kirtan", tuple(reasons)

    if not reasons:
        reasons.append("needs_manual_source_review")
    return "review", "unknown", tuple(reasons)


def write_source_manifest(
    candidates: Iterable[SgpcVideoCandidate],
    path: str | Path = DEFAULT_SOURCE_MANIFEST,
) -> None:
    manifest_path = Path(path)
    manifest_path.parent.mkdir(parents=True, exist_ok=True)
    with manifest_path.open("w", encoding="utf-8") as output:
        for candidate in candidates:
            output.write(json.dumps(candidate.to_dict(), ensure_ascii=False, separators=(",", ":")))
            output.write("\n")


def read_source_manifest(path: str | Path = DEFAULT_SOURCE_MANIFEST) -> list[SgpcVideoCandidate]:
    manifest_path = Path(path)
    if not manifest_path.exists():
        return []
    candidates: list[SgpcVideoCandidate] = []
    for line_number, raw_line in enumerate(manifest_path.read_text(encoding="utf-8").splitlines(), 1):
        line = raw_line.strip()
        if not line:
            continue
        try:
            payload = json.loads(line)
            candidates.append(_candidate_from_manifest_row(payload))
        except (TypeError, ValueError, json.JSONDecodeError) as exc:
            raise ValueError(f"Invalid SGPC source manifest line {line_number}: {exc}") from exc
    return candidates


def _candidate_from_manifest_row(row: dict[str, Any]) -> SgpcVideoCandidate:
    return SgpcVideoCandidate(
        url=str(row["url"]),
        video_id=str(row["video_id"]),
        title=str(row["title"]),
        webpage_url=str(row.get("webpage_url", "")),
        uploader_id=str(row.get("uploader_id", "")),
        channel=str(row.get("channel", "")),
        duration_s=_optional_int(row.get("duration_s")),
        duration_string=str(row.get("duration_string", "")),
        upload_date=str(row.get("upload_date", "")),
        was_live=_optional_bool(row.get("was_live")),
        caption_languages=tuple(str(value) for value in row.get("caption_languages", [])),
        caption_formats={
            str(language): tuple(str(item) for item in formats)
            for language, formats in dict(row.get("caption_formats", {})).items()
        },
        decision=str(row.get("decision", "review")),
        content_kind=str(row.get("content_kind", "unknown")),
        reasons=tuple(str(value) for value in row.get("reasons", [])),
    )


def _caption_formats(info: dict[str, Any]) -> dict[str, tuple[str, ...]]:
    automatic_captions = info.get("automatic_captions") or {}
    if not isinstance(automatic_captions, dict):
        return {}
    formats: dict[str, tuple[str, ...]] = {}
    for language, tracks in automatic_captions.items():
        if language not in PUNJABI_CAPTION_LANGUAGES:
            continue
        if not isinstance(tracks, list):
            continue
        extensions = sorted(
            {
                str(track.get("ext"))
                for track in tracks
                if isinstance(track, dict) and track.get("ext")
            }
        )
        if extensions:
            formats[str(language)] = tuple(extensions)
    return formats


def _normalize_text(value: str) -> str:
    return re.sub(r"\s+", " ", value.casefold()).strip()


def _optional_int(value: Any) -> int | None:
    if value in {None, ""}:
        return None
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _optional_bool(value: Any) -> bool | None:
    if value in {None, ""}:
        return None
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        normalized = value.strip().casefold()
        if normalized in {"true", "1", "yes"}:
            return True
        if normalized in {"false", "0", "no"}:
            return False
    return bool(value)


def _run_command(command: list[str], *, action: str) -> subprocess.CompletedProcess[str]:
    try:
        result = subprocess.run(
            command,
            check=False,
            capture_output=True,
            text=True,
        )
    except FileNotFoundError as exc:
        raise RuntimeError(f"{command[0]} is required to {action}") from exc
    if result.returncode != 0:
        detail = (result.stderr or result.stdout).strip()
        raise RuntimeError(f"Could not {action}: {detail}")
    return result
