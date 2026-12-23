from __future__ import annotations

import json
import math
import os
import re
import subprocess
from difflib import SequenceMatcher
from collections import Counter, defaultdict
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Iterable, Sequence
from urllib.parse import parse_qs, urlparse

from .gurmukhi_units import (
    GurmukhiUnitRecord,
    load_gurmukhi_unit_records,
    normalize_model_gurmukhi,
    tokenize_akhar_units,
    tokenize_word_units,
)
from .recordings import register_recording


SOURCE_TYPE = "youtube_auto_caption_teacher"
DEFAULT_URL_FILE = Path("data/youtube_caption_teacher_urls.txt")
DEFAULT_OUTPUT_ROOT = Path("data/phase1/youtube_caption_teacher")
DEFAULT_RECORDING_MANIFEST = Path("data/phase1/recordings/manifest.jsonl")
DEFAULT_GURMUKHI_UNITS = Path("data/derived/sggs_gurmukhi_units.jsonl")
DEFAULT_CAPTION_LANGUAGES = ("pa-orig", "pa")
DEFAULT_MIN_CONFIDENCE = 0.66
DEFAULT_MIN_CORRECTION_SIMILARITY = 0.72
DEFAULT_MAX_CANONICAL_SPAN_WORDS = 2
DEFAULT_AUDIO_FORMAT = "mp3"
DEFAULT_AUDIO_QUALITY = "0"
DEFAULT_AUDIO_SOURCE_FORMAT = "bestaudio/best"
DEFAULT_LOCAL_SHABAD_WINDOW_MS = 180_000
DEFAULT_LOCAL_SHABAD_MIN_WINDOW_MS = 15_000
DEFAULT_LOCAL_SHABAD_SPLIT_SECONDARY_RATIO = 0.30
DEFAULT_LOCAL_SHABAD_MIN_DURATION_MS = 30 * 60 * 1000
DEFAULT_LOCAL_SHABAD_MIN_TOKEN_COUNT = 240
DEFAULT_LOCAL_SHABAD_MIN_TOP_VOTE = 1_000
DEFAULT_LOCAL_SHABAD_MIN_TOP_RATIO = 1.20
DEFAULT_LOCAL_SHABAD_MIN_TOP_MARGIN = 10_000
DEFAULT_LOCAL_SHABAD_EQUIVALENT_TOP_RATIO = 1.12
DEFAULT_LOCAL_SHABAD_CLUSTER_THIRD_RATIO = 1.50

SAFE_PROPOSAL_STATUSES = frozenset(
    {
        "exact",
        "orthographic_variant",
        "sequence_safe",
    }
)
REVIEW_ONLY_PROPOSAL_STATUSES = frozenset({"contextual_guess", "phrase_match"})
LEGACY_REVIEWABLE_PROPOSAL_STATUSES = frozenset({"matched", "corrected"})
REVIEWABLE_PROPOSAL_STATUSES = (
    SAFE_PROPOSAL_STATUSES
    | REVIEW_ONLY_PROPOSAL_STATUSES
    | LEGACY_REVIEWABLE_PROPOSAL_STATUSES
)

GURMUKHI_RE = re.compile(r"[\u0a00-\u0a7f]+")
CAPTION_WORD_RE = re.compile(r"[\u0a00-\u0a7f]+|[A-Za-z0-9_<>.'-]+")
UNKNOWN_RE = re.compile(r"<\s*unk\s*>", re.IGNORECASE)
SPEAKER_RE = re.compile(r"(^|\s)>+\s*")
BRACKETED_NOISE_RE = re.compile(r"\[[^\]]+\]", re.IGNORECASE)


@dataclass(frozen=True)
class CaptionToken:
    token_id: str
    video_id: str
    language: str
    token_text: str
    normalized_text: str
    start_ms: int
    end_ms: int
    event_index: int
    segment_index: int
    token_index: int
    event_text: str

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class CanonicalWordPosition:
    position_id: int
    shabad_id: str
    line_id: str
    line_order: int
    word_index: int
    word: str
    akhar_units: tuple[str, ...]


@dataclass(frozen=True)
class CanonicalTokenSpan:
    position_start_id: int
    position_end_id: int
    shabad_id: str
    line_id: str
    line_order: int
    word_start: int
    word_end: int
    words: tuple[str, ...]
    akhar_units: tuple[str, ...]


@dataclass(frozen=True)
class AlignmentProposal:
    proposal_id: str
    source_type: str
    video_id: str
    caption_language: str
    status: str
    token_start_index: int
    token_end_index: int
    token_start_ms: int
    token_end_ms: int
    source_token_ids: tuple[str, ...]
    raw_caption_words: tuple[str, ...]
    normalized_caption_words: tuple[str, ...]
    candidate_shabad_id: str
    candidate_line_id: str
    line_order: int | None
    word_start_index: int | None
    word_end_index: int | None
    confidence: float
    alignment_reason: str
    canonical_words: tuple[str, ...]

    def to_dict(self) -> dict[str, Any]:
        return {
            "proposal_id": self.proposal_id,
            "source_type": self.source_type,
            "video_id": self.video_id,
            "caption_language": self.caption_language,
            "status": self.status,
            "token_start_index": self.token_start_index,
            "token_end_index": self.token_end_index,
            "token_start_ms": self.token_start_ms,
            "token_end_ms": self.token_end_ms,
            "source_token_ids": list(self.source_token_ids),
            "raw_caption_words": list(self.raw_caption_words),
            "normalized_caption_words": list(self.normalized_caption_words),
            "candidate_shabad_id": self.candidate_shabad_id,
            "candidate_line_id": self.candidate_line_id,
            "line_order": self.line_order,
            "word_start_index": self.word_start_index,
            "word_end_index": self.word_end_index,
            "confidence": round(self.confidence, 4),
            "alignment_reason": self.alignment_reason,
            "canonical_words": list(self.canonical_words),
            "review_tier": proposal_review_tier(self),
            "training_candidate": proposal_is_training_safe(self),
        }


@dataclass(frozen=True)
class ShabadVoteIndex:
    exact_word_index: dict[str, frozenset[str]]
    loose_word_index: dict[str, frozenset[str]]
    speech_word_index: dict[str, frozenset[str]]
    exact_pair_index: dict[tuple[str, str], frozenset[str]]
    loose_pair_index: dict[tuple[str, str], frozenset[str]]
    speech_pair_index: dict[tuple[str, str], frozenset[str]]


@dataclass(frozen=True)
class YoutubeCaptionTeacherResult:
    url: str
    video_id: str
    title: str
    output_dir: Path
    audio_path: Path
    caption_paths: tuple[Path, ...]
    caption_token_count: int
    matched_proposal_count: int
    unresolved_proposal_count: int
    recording_id: str
    safe_training_proposal_count: int = 0
    review_only_proposal_count: int = 0
    duplicate_caption_token_count: int = 0

    @property
    def proposal_count(self) -> int:
        return (
            self.safe_training_proposal_count
            + self.review_only_proposal_count
            + self.unresolved_proposal_count
        )


def proposal_is_training_safe(proposal: AlignmentProposal | dict[str, Any]) -> bool:
    if isinstance(proposal, AlignmentProposal):
        status = proposal.status
    else:
        status = str(proposal.get("status", ""))
    return status in SAFE_PROPOSAL_STATUSES


def proposal_is_review_only(proposal: AlignmentProposal | dict[str, Any]) -> bool:
    if isinstance(proposal, AlignmentProposal):
        status = proposal.status
    else:
        status = str(proposal.get("status", ""))
    return status in REVIEW_ONLY_PROPOSAL_STATUSES


def proposal_is_reviewable(proposal: AlignmentProposal | dict[str, Any]) -> bool:
    if isinstance(proposal, AlignmentProposal):
        status = proposal.status
    else:
        status = str(proposal.get("status", ""))
    return status in REVIEWABLE_PROPOSAL_STATUSES


def proposal_review_tier(proposal: AlignmentProposal | dict[str, Any]) -> str:
    if proposal_is_training_safe(proposal):
        return "training_safe"
    if proposal_is_review_only(proposal):
        return "review_only"
    status = proposal.status if isinstance(proposal, AlignmentProposal) else str(proposal.get("status", ""))
    if status in LEGACY_REVIEWABLE_PROPOSAL_STATUSES:
        return "legacy_reviewable"
    return "unresolved"


def read_url_queue(path: str | Path) -> list[str]:
    queue_path = Path(path)
    if not queue_path.exists():
        return []
    urls: list[str] = []
    seen: set[str] = set()
    for raw_line in queue_path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        if line not in seen:
            urls.append(line)
            seen.add(line)
    return urls


def parse_youtube_video_id(url: str) -> str:
    parsed = urlparse(url)
    if parsed.hostname in {"youtu.be", "www.youtu.be"}:
        candidate = parsed.path.strip("/").split("/")[0]
        if candidate:
            return candidate
    query_id = (parse_qs(parsed.query).get("v") or [""])[0]
    if query_id:
        return query_id
    path_parts = [part for part in parsed.path.split("/") if part]
    for marker in ("shorts", "embed", "live"):
        if marker in path_parts:
            index = path_parts.index(marker)
            if index + 1 < len(path_parts):
                return path_parts[index + 1]
    match = re.search(r"(?:v=|youtu\.be/|/shorts/)([A-Za-z0-9_-]{6,})", url)
    if match:
        return match.group(1)
    raise ValueError(f"Could not determine YouTube video ID from URL: {url}")


def ingest_youtube_caption_teacher(
    *,
    url: str,
    units_path: str | Path = DEFAULT_GURMUKHI_UNITS,
    output_root: str | Path = DEFAULT_OUTPUT_ROOT,
    recording_manifest_path: str | Path = DEFAULT_RECORDING_MANIFEST,
    yt_dlp_command: str = "yt-dlp",
    caption_languages: Sequence[str] = DEFAULT_CAPTION_LANGUAGES,
    audio_format: str = DEFAULT_AUDIO_FORMAT,
    audio_quality: str = DEFAULT_AUDIO_QUALITY,
    audio_source_format: str = DEFAULT_AUDIO_SOURCE_FORMAT,
    min_confidence: float = DEFAULT_MIN_CONFIDENCE,
    force: bool = False,
    download: bool = True,
    register: bool = True,
    source_context: dict[str, Any] | None = None,
) -> YoutubeCaptionTeacherResult:
    video_id = parse_youtube_video_id(url)
    output_dir = Path(output_root) / video_id
    output_dir.mkdir(parents=True, exist_ok=True)

    info = (
        _video_info(url, yt_dlp_command=yt_dlp_command)
        if download
        else _existing_video_info(output_dir)
    )
    if info:
        (output_dir / "video_info.json").write_text(
            json.dumps(info, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        video_id = str(info.get("id") or video_id)
        if output_dir.name != video_id:
            next_output_dir = Path(output_root) / video_id
            next_output_dir.mkdir(parents=True, exist_ok=True)
            output_dir = next_output_dir

    if download:
        _download_audio(
            url,
            output_dir,
            yt_dlp_command=yt_dlp_command,
            audio_format=audio_format,
            audio_quality=audio_quality,
            audio_source_format=audio_source_format,
            force=force,
        )
        _download_captions(
            url,
            output_dir,
            yt_dlp_command=yt_dlp_command,
            caption_languages=caption_languages,
            force=force,
        )

    audio_path = _find_audio_path(output_dir)
    caption_paths = _caption_paths(output_dir, caption_languages)
    parsed_tokens = parse_caption_files(caption_paths, video_id=video_id)
    tokens, duplicate_caption_token_count = dedupe_caption_tokens(parsed_tokens)
    token_path = output_dir / "caption_tokens.jsonl"
    write_jsonl((token.to_dict() for token in tokens), token_path)

    records = load_gurmukhi_unit_records(units_path)
    dominant_shabad_source = ""
    dominant_shabad_id, shabad_vote_counts = (
        ("", {}) if force else _dominant_shabad_from_existing_summary(output_dir, records)
    )
    if dominant_shabad_id:
        dominant_shabad_source = "existing_summary"
    else:
        dominant_shabad_id, shabad_vote_counts = _infer_dominant_shabad_from_caption_tokens(
            tokens,
            records,
        )
        if dominant_shabad_id:
            dominant_shabad_source = "caption_token_vote"

    sanitizer_mode = "dominant_shabad_context_span"
    if _should_use_local_shabad_windows(tokens, shabad_vote_counts):
        proposals = sanitize_caption_tokens_by_local_shabad_windows(
            tokens,
            records,
            min_confidence=min_confidence,
        )
        local_vote_counts = _shabad_vote_counts(proposals)
        if local_vote_counts:
            shabad_vote_counts = local_vote_counts
            dominant_shabad_id = _dominant_shabad_id(local_vote_counts)
        dominant_shabad_source = "local_shabad_window_vote"
        sanitizer_mode = "local_shabad_window_context_span"
    else:
        initial_proposals: list[AlignmentProposal] = []
        if not dominant_shabad_id:
            initial_proposals = sanitize_caption_tokens(
                tokens,
                records,
                min_confidence=min_confidence,
            )
            shabad_vote_counts = _shabad_vote_counts(initial_proposals)
            dominant_shabad_id = _dominant_shabad_id(shabad_vote_counts)
            if dominant_shabad_id:
                dominant_shabad_source = "corpus_alignment_vote"
        shabad_records = (
            [record for record in records if record.shabad_id == dominant_shabad_id]
            if dominant_shabad_id
            else records
        )
        proposals = (
            sanitize_caption_tokens(
                tokens,
                shabad_records,
                min_confidence=min_confidence,
            )
            if dominant_shabad_id
            else initial_proposals
        )
    proposal_path = output_dir / "canonical_alignment_proposals.jsonl"
    write_jsonl((proposal.to_dict() for proposal in proposals), proposal_path)

    title = str(info.get("title") or video_id)
    recording_id = f"yt_{_slug(video_id)}"
    summary = _summary_payload(
        url=url,
        video_id=video_id,
        title=title,
        output_dir=output_dir,
        audio_path=audio_path,
        caption_paths=caption_paths,
        tokens=tokens,
        proposals=proposals,
        recording_id=recording_id,
        min_confidence=min_confidence,
        dominant_shabad_id=dominant_shabad_id,
        dominant_shabad_source=dominant_shabad_source,
        shabad_vote_counts=shabad_vote_counts,
        sanitizer_mode=sanitizer_mode,
        duplicate_caption_token_count=duplicate_caption_token_count,
        source_context=source_context or {},
    )
    (output_dir / "summary.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    (output_dir / "summary.md").write_text(_summary_markdown(summary), encoding="utf-8")

    if register:
        _register_teacher_recording(
            output_dir=output_dir,
            audio_path=audio_path,
            manifest_path=Path(recording_manifest_path),
            recording_id=recording_id,
            url=url,
            video_id=video_id,
            title=title,
            caption_languages=caption_languages,
            dominant_shabad_id=dominant_shabad_id,
            source_context=source_context or {},
        )

    safe = sum(1 for proposal in proposals if proposal_is_training_safe(proposal))
    review_only = sum(1 for proposal in proposals if proposal_is_review_only(proposal))
    matched = sum(1 for proposal in proposals if proposal_is_reviewable(proposal))
    unresolved = sum(1 for proposal in proposals if proposal.status == "unresolved")
    return YoutubeCaptionTeacherResult(
        url=url,
        video_id=video_id,
        title=title,
        output_dir=output_dir,
        audio_path=audio_path,
        caption_paths=caption_paths,
        caption_token_count=len(tokens),
        matched_proposal_count=matched,
        unresolved_proposal_count=unresolved,
        recording_id=recording_id,
        safe_training_proposal_count=safe,
        review_only_proposal_count=review_only,
        duplicate_caption_token_count=duplicate_caption_token_count,
    )


def parse_caption_files(
    caption_paths: Iterable[str | Path],
    *,
    video_id: str,
) -> list[CaptionToken]:
    tokens: list[CaptionToken] = []
    for path in caption_paths:
        caption_path = Path(path)
        language = _language_from_caption_path(caption_path)
        tokens.extend(
            parse_json3_caption_tokens(
                caption_path,
                video_id=video_id,
                language=language,
                first_token_index=len(tokens),
            )
        )
    return tokens


def dedupe_caption_tokens(tokens: Sequence[CaptionToken]) -> tuple[list[CaptionToken], int]:
    unique: list[CaptionToken] = []
    seen: set[tuple[str, int, int, str, str]] = set()
    duplicate_count = 0
    for token in tokens:
        key = (
            token.video_id,
            token.start_ms,
            token.end_ms,
            token.normalized_text,
            sanitize_caption_text(token.event_text),
        )
        if key in seen:
            duplicate_count += 1
            continue
        seen.add(key)
        unique.append(token)
    return unique, duplicate_count


def parse_json3_caption_tokens(
    path: str | Path,
    *,
    video_id: str,
    language: str,
    first_token_index: int = 0,
) -> list[CaptionToken]:
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    events = data.get("events", [])
    if not isinstance(events, list):
        return []

    tokens: list[CaptionToken] = []
    absolute_token_index = first_token_index
    for event_index, event in enumerate(events):
        if not isinstance(event, dict):
            continue
        segs = event.get("segs") or []
        if not isinstance(segs, list):
            continue
        event_start = _int_or_default(event.get("tStartMs"), 0)
        event_end = _event_end_ms(events, event_index, event_start)
        event_text = sanitize_caption_text(
            "".join(str(seg.get("utf8", "")) for seg in segs if isinstance(seg, dict))
        )
        for segment_index, segment in enumerate(segs):
            if not isinstance(segment, dict):
                continue
            segment_text = sanitize_caption_text(str(segment.get("utf8", "")))
            if not segment_text:
                continue
            words = split_caption_words(segment_text)
            if not words:
                continue
            segment_start = event_start + _int_or_default(segment.get("tOffsetMs"), 0)
            segment_end = _segment_end_ms(segs, segment_index, event_start, event_end)
            token_duration = max(1, segment_end - segment_start)
            for token_index, raw_word in enumerate(words):
                token_start = segment_start + math.floor(token_duration * token_index / len(words))
                token_end = segment_start + math.floor(token_duration * (token_index + 1) / len(words))
                token_id = f"{video_id}:{language}:{absolute_token_index:06d}"
                tokens.append(
                    CaptionToken(
                        token_id=token_id,
                        video_id=video_id,
                        language=language,
                        token_text=raw_word,
                        normalized_text=normalize_caption_word(raw_word),
                        start_ms=token_start,
                        end_ms=max(token_start + 1, token_end),
                        event_index=event_index,
                        segment_index=segment_index,
                        token_index=absolute_token_index,
                        event_text=event_text,
                    )
                )
                absolute_token_index += 1
    return tokens


def sanitize_caption_text(text: str) -> str:
    cleaned = text.replace("\n", " ")
    cleaned = SPEAKER_RE.sub(" ", cleaned)
    cleaned = UNKNOWN_RE.sub(" ", cleaned)
    cleaned = BRACKETED_NOISE_RE.sub(" ", cleaned)
    cleaned = cleaned.replace("\u200b", "")
    return " ".join(cleaned.split())


def split_caption_words(text: str) -> list[str]:
    return [
        word
        for word in CAPTION_WORD_RE.findall(text)
        if sanitize_caption_text(word) and not UNKNOWN_RE.fullmatch(word)
    ]


def normalize_caption_word(text: str) -> str:
    words = tokenize_word_units(sanitize_caption_text(text))
    return " ".join(words)


def sanitize_caption_tokens(
    tokens: Sequence[CaptionToken],
    records: Iterable[GurmukhiUnitRecord],
    *,
    min_confidence: float = DEFAULT_MIN_CONFIDENCE,
) -> list[AlignmentProposal]:
    record_list = list(records)
    positions = _canonical_word_positions(record_list)
    if not positions:
        return [_unresolved_token_proposal(token) for token in tokens]
    if _is_single_shabad_records(record_list):
        return _sanitize_caption_tokens_against_shabad(
            tokens,
            record_list,
            min_confidence=min_confidence,
        )

    exact_index = _exact_word_position_index(positions)
    proposals: list[AlignmentProposal] = []
    for language, language_tokens in _caption_tokens_by_language(tokens).items():
        last_position: CanonicalWordPosition | None = None
        for token_index, token in enumerate(language_tokens):
            proposal, last_position = _sanitize_caption_token(
                token,
                language_tokens,
                token_index,
                positions,
                exact_index,
                last_position=last_position,
                min_confidence=min_confidence,
            )
            proposals.append(proposal)

    return sorted(
        proposals,
        key=lambda proposal: (
            proposal.token_start_ms,
            proposal.caption_language,
            proposal.token_start_index,
        ),
    )


def sanitize_caption_tokens_by_local_shabad_windows(
    tokens: Sequence[CaptionToken],
    records: Iterable[GurmukhiUnitRecord],
    *,
    min_confidence: float = DEFAULT_MIN_CONFIDENCE,
    window_ms: int = DEFAULT_LOCAL_SHABAD_WINDOW_MS,
) -> list[AlignmentProposal]:
    record_list = list(records)
    if not record_list:
        return [_unresolved_token_proposal(token) for token in tokens]

    records_by_shabad: defaultdict[str, list[GurmukhiUnitRecord]] = defaultdict(list)
    for record in record_list:
        records_by_shabad[record.shabad_id].append(record)

    vote_index = _caption_shabad_vote_index(record_list)
    proposals: list[AlignmentProposal] = []
    for language_tokens in _caption_tokens_by_language(tokens).values():
        for shabad_id, group_tokens in _local_shabad_token_groups(
            language_tokens,
            vote_index,
            window_ms=window_ms,
        ):
            if shabad_id:
                proposals.extend(
                    _sanitize_caption_tokens_against_shabad(
                        group_tokens,
                        records_by_shabad[shabad_id],
                        min_confidence=min_confidence,
                    )
                )
            else:
                proposals.extend(_unresolved_token_proposal(token) for token in group_tokens)

    return sorted(
        proposals,
        key=lambda proposal: (
            proposal.token_start_ms,
            proposal.caption_language,
            proposal.token_start_index,
        ),
    )


def write_jsonl(rows: Iterable[dict[str, Any]], path: str | Path) -> None:
    output_path = Path(path)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    with output_path.open("w", encoding="utf-8") as output:
        for row in rows:
            output.write(json.dumps(row, ensure_ascii=False, separators=(",", ":")))
            output.write("\n")


def _video_info(url: str, *, yt_dlp_command: str) -> dict[str, Any]:
    result = _run_command(
        [yt_dlp_command, "--dump-single-json", "--no-playlist", url],
        action="read YouTube metadata",
    )
    return json.loads(result.stdout)


def _existing_video_info(output_dir: Path) -> dict[str, Any]:
    for path in (output_dir / "video_info.json", output_dir / "audio.info.json"):
        if not path.exists():
            continue
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            continue
        if isinstance(payload, dict):
            return payload
    return {}


def _download_audio(
    url: str,
    output_dir: Path,
    *,
    yt_dlp_command: str,
    audio_format: str,
    audio_quality: str,
    audio_source_format: str,
    force: bool,
) -> None:
    if not force and _audio_candidates(output_dir):
        return
    command = [
        yt_dlp_command,
        "--no-playlist",
        "-f",
        audio_source_format,
        "--extract-audio",
        "--audio-format",
        audio_format,
        "--audio-quality",
        audio_quality,
        "--output",
        str(output_dir / "audio.%(ext)s"),
        url,
    ]
    if force:
        command.insert(1, "--force-overwrites")
    _run_command(command, action="download YouTube audio")


def _download_captions(
    url: str,
    output_dir: Path,
    *,
    yt_dlp_command: str,
    caption_languages: Sequence[str],
    force: bool,
) -> None:
    if not force and _caption_paths(output_dir, caption_languages):
        return
    command = [
        yt_dlp_command,
        "--no-playlist",
        "--skip-download",
        "--write-auto-subs",
        "--sub-langs",
        ",".join(caption_languages),
        "--sub-format",
        "json3",
        "--output",
        str(output_dir / "captions"),
        url,
    ]
    if force:
        command.insert(1, "--force-overwrites")
    _run_command(command, action="download YouTube captions")
    _normalize_downloaded_caption_names(output_dir, caption_languages)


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


def _find_audio_path(output_dir: Path) -> Path:
    candidates = _audio_candidates(output_dir)
    if not candidates:
        raise RuntimeError(f"No downloaded audio file found under {output_dir}")
    return candidates[0]


def _audio_candidates(output_dir: Path) -> list[Path]:
    return sorted(
        path
        for path in output_dir.glob("audio.*")
        if path.is_file() and path.suffix not in {".json", ".json3", ".part", ".ytdl"}
    )


def _caption_paths(output_dir: Path, caption_languages: Sequence[str]) -> tuple[Path, ...]:
    _normalize_downloaded_caption_names(output_dir, caption_languages)
    paths = []
    for language in caption_languages:
        path = output_dir / f"captions.{language}.json3"
        if path.exists():
            paths.append(path)
    return tuple(paths)


def _normalize_downloaded_caption_names(
    output_dir: Path,
    caption_languages: Sequence[str],
) -> None:
    for path in sorted(output_dir.glob("captions*.json3")):
        language = _language_from_caption_path(path, known_languages=caption_languages)
        if not language:
            continue
        canonical = output_dir / f"captions.{language}.json3"
        if path == canonical:
            continue
        if canonical.exists():
            path.unlink()
            continue
        path.rename(canonical)


def _language_from_caption_path(
    path: Path,
    known_languages: Sequence[str] = DEFAULT_CAPTION_LANGUAGES,
) -> str:
    name = path.name
    for language in sorted(known_languages, key=len, reverse=True):
        if name.endswith(f".{language}.json3") or f".{language}." in name:
            return language
    match = re.search(r"\.([A-Za-z0-9_-]+)\.json3$", name)
    return match.group(1) if match else ""


def _event_end_ms(events: Sequence[Any], event_index: int, event_start: int) -> int:
    event = events[event_index]
    duration = _int_or_none(event.get("dDurationMs")) if isinstance(event, dict) else None
    if duration and duration > 0:
        return event_start + duration
    for next_event in events[event_index + 1 :]:
        if isinstance(next_event, dict):
            next_start = _int_or_none(next_event.get("tStartMs"))
            if next_start is not None and next_start > event_start:
                return next_start
    return event_start + 2000


def _segment_end_ms(
    segments: Sequence[Any],
    segment_index: int,
    event_start: int,
    event_end: int,
) -> int:
    segment = segments[segment_index]
    segment_start = event_start + _int_or_default(segment.get("tOffsetMs"), 0)
    for next_segment in segments[segment_index + 1 :]:
        if not isinstance(next_segment, dict):
            continue
        next_text = sanitize_caption_text(str(next_segment.get("utf8", "")))
        next_offset = _int_or_none(next_segment.get("tOffsetMs"))
        if next_text and next_offset is not None:
            next_start = event_start + next_offset
            if next_start > segment_start:
                return next_start
    return max(segment_start + 1, event_end)


def _int_or_default(value: Any, default: int) -> int:
    parsed = _int_or_none(value)
    return default if parsed is None else parsed


def _int_or_none(value: Any) -> int | None:
    try:
        return int(float(str(value)))
    except (TypeError, ValueError):
        return None


def _canonical_word_positions(
    records: Iterable[GurmukhiUnitRecord],
) -> list[CanonicalWordPosition]:
    positions: list[CanonicalWordPosition] = []
    for record in records:
        for word_index, word in enumerate(record.word_units):
            positions.append(
                CanonicalWordPosition(
                    position_id=len(positions),
                    shabad_id=record.shabad_id,
                    line_id=record.line_id,
                    line_order=record.line_order,
                    word_index=word_index,
                    word=word,
                    akhar_units=tuple(tokenize_akhar_units(word)),
                )
            )
    return positions


def _is_single_shabad_records(records: Sequence[GurmukhiUnitRecord]) -> bool:
    shabad_ids = {record.shabad_id for record in records}
    return len(shabad_ids) == 1


def _canonical_token_spans(
    records: Sequence[GurmukhiUnitRecord],
    *,
    max_words: int = DEFAULT_MAX_CANONICAL_SPAN_WORDS,
) -> list[CanonicalTokenSpan]:
    spans: list[CanonicalTokenSpan] = []
    position_id = 0
    for record in records:
        words = tuple(record.word_units)
        for start in range(len(words)):
            for end in range(start + 1, min(len(words), start + max_words) + 1):
                span_words = words[start:end]
                spans.append(
                    CanonicalTokenSpan(
                        position_start_id=position_id + start,
                        position_end_id=position_id + end,
                        shabad_id=record.shabad_id,
                        line_id=record.line_id,
                        line_order=record.line_order,
                        word_start=start,
                        word_end=end,
                        words=span_words,
                        akhar_units=tuple(tokenize_akhar_units(" ".join(span_words))),
                    )
                )
        position_id += len(words)
    return spans


def _spans_by_start_position(
    spans: Sequence[CanonicalTokenSpan],
) -> dict[int, tuple[CanonicalTokenSpan, ...]]:
    pending: dict[int, list[CanonicalTokenSpan]] = defaultdict(list)
    for span in spans:
        pending[span.position_start_id].append(span)
    return {position_id: tuple(position_spans) for position_id, position_spans in pending.items()}


def _spans_by_end_position(
    spans: Sequence[CanonicalTokenSpan],
) -> dict[int, tuple[CanonicalTokenSpan, ...]]:
    pending: dict[int, list[CanonicalTokenSpan]] = defaultdict(list)
    for span in spans:
        pending[span.position_end_id].append(span)
    return {position_id: tuple(position_spans) for position_id, position_spans in pending.items()}


def _spans_by_line_id(
    spans: Sequence[CanonicalTokenSpan],
) -> dict[str, tuple[CanonicalTokenSpan, ...]]:
    pending: dict[str, list[CanonicalTokenSpan]] = defaultdict(list)
    for span in spans:
        pending[span.line_id].append(span)
    return {line_id: tuple(line_spans) for line_id, line_spans in pending.items()}


def _spans_by_loose_initial(
    spans: Sequence[CanonicalTokenSpan],
) -> dict[str, tuple[CanonicalTokenSpan, ...]]:
    pending: dict[str, list[CanonicalTokenSpan]] = defaultdict(list)
    for span in spans:
        key = _loose_gurmukhi_key("".join(span.words))
        if key:
            pending[key[0]].append(span)
    return {initial: tuple(initial_spans) for initial, initial_spans in pending.items()}


def _sanitize_caption_tokens_against_shabad(
    tokens: Sequence[CaptionToken],
    records: Sequence[GurmukhiUnitRecord],
    *,
    min_confidence: float,
) -> list[AlignmentProposal]:
    positions = _canonical_word_positions(records)
    spans = _canonical_token_spans(records)
    spans_by_start = _spans_by_start_position(spans)
    spans_by_end = _spans_by_end_position(spans)
    spans_by_line = _spans_by_line_id(spans)
    spans_by_initial = _spans_by_loose_initial(spans)
    proposals: list[AlignmentProposal] = []
    for _language, language_tokens in _caption_tokens_by_language(tokens).items():
        last_position: CanonicalWordPosition | None = None
        last_token: CaptionToken | None = None
        for token_index, token in enumerate(language_tokens):
            proposal, last_position = _sanitize_caption_token_against_shabad(
                token,
                language_tokens,
                token_index,
                spans,
                spans_by_start,
                spans_by_end,
                spans_by_line,
                spans_by_initial,
                positions,
                last_position=last_position,
                last_token=last_token,
                min_confidence=min_confidence,
            )
            if proposal_is_training_safe(proposal):
                last_token = token
            proposals.append(proposal)
    return sorted(
        proposals,
        key=lambda proposal: (
            proposal.token_start_ms,
            proposal.caption_language,
            proposal.token_start_index,
        ),
    )


def _caption_tokens_by_language(
    tokens: Sequence[CaptionToken],
) -> dict[str, list[CaptionToken]]:
    grouped: dict[str, list[CaptionToken]] = {}
    for token in tokens:
        grouped.setdefault(token.language, []).append(token)
    return {
        language: sorted(language_tokens, key=lambda token: (token.start_ms, token.token_index))
        for language, language_tokens in grouped.items()
    }


def _exact_word_position_index(
    positions: Sequence[CanonicalWordPosition],
) -> dict[str, tuple[CanonicalWordPosition, ...]]:
    pending: dict[str, list[CanonicalWordPosition]] = defaultdict(list)
    for position in positions:
        pending[position.word].append(position)
    return {word: tuple(candidates) for word, candidates in pending.items()}


def _sanitize_caption_token(
    token: CaptionToken,
    language_tokens: Sequence[CaptionToken],
    token_index: int,
    positions: Sequence[CanonicalWordPosition],
    exact_index: dict[str, tuple[CanonicalWordPosition, ...]],
    *,
    last_position: CanonicalWordPosition | None,
    min_confidence: float,
) -> tuple[AlignmentProposal, CanonicalWordPosition | None]:
    caption_word = token.normalized_text
    if not caption_word:
        return _unresolved_token_proposal(token), last_position

    exact = _nearest_exact_position(
        exact_index.get(caption_word, ()),
        positions,
        last_position=last_position,
        future_words=_future_caption_words(language_tokens, token_index),
    )
    if exact is not None:
        return (
            _token_position_proposal(
                token,
                exact,
                status="exact",
                confidence=1.0 if _is_next_position(last_position, exact) else 0.86,
                reason="next_canonical_word"
                if _is_next_position(last_position, exact)
                else "exact_word_anchor",
            ),
            exact,
        )

    neighbor = _best_neighbor_position(
        caption_word,
        positions,
        last_position=last_position,
    )
    if neighbor is not None and neighbor[1] >= min_confidence:
        position, confidence, reason = neighbor
        return (
            _token_position_proposal(
                token,
                position,
                status="sequence_safe",
                confidence=confidence,
                reason=reason,
            ),
            position,
        )

    return _unresolved_token_proposal(token), last_position


def _sanitize_caption_token_against_shabad(
    token: CaptionToken,
    language_tokens: Sequence[CaptionToken],
    token_index: int,
    spans: Sequence[CanonicalTokenSpan],
    spans_by_start: dict[int, tuple[CanonicalTokenSpan, ...]],
    spans_by_end: dict[int, tuple[CanonicalTokenSpan, ...]],
    spans_by_line: dict[str, tuple[CanonicalTokenSpan, ...]],
    spans_by_initial: dict[str, tuple[CanonicalTokenSpan, ...]],
    positions: Sequence[CanonicalWordPosition],
    *,
    last_position: CanonicalWordPosition | None,
    last_token: CaptionToken | None,
    min_confidence: float,
) -> tuple[AlignmentProposal, CanonicalWordPosition | None]:
    caption_word = token.normalized_text
    if not caption_word:
        return _unresolved_token_proposal(token), last_position

    candidate = _best_context_span(
        caption_word,
        language_tokens,
        token_index,
        spans,
        spans_by_start,
        spans_by_end,
        spans_by_line,
        spans_by_initial,
        positions,
        last_position=last_position,
        last_token=last_token,
        current_token=token,
        min_confidence=min_confidence,
    )
    if candidate is None:
        return _unresolved_token_proposal(token), last_position

    span, confidence, reason = candidate
    status = _proposal_status_for_span(caption_word, span, reason)
    return (
        _token_span_proposal(
            token,
            span,
            status=status,
            confidence=confidence,
            reason=reason,
        ),
        positions[span.position_end_id - 1],
    )


def _proposal_status_for_span(
    caption_word: str,
    span: CanonicalTokenSpan,
    reason: str,
) -> str:
    if len(span.words) == 1 and caption_word == span.words[0]:
        return "exact"
    if reason == "orthographic_variant_in_shabad" or _is_one_word_orthographic_variant(
        caption_word,
        span,
    ):
        return "orthographic_variant"
    if reason in {"next_canonical_word", "corrected_to_next_canonical_word"}:
        return "sequence_safe"
    return "contextual_guess"


def _is_one_word_orthographic_variant(caption_word: str, span: CanonicalTokenSpan) -> bool:
    if len(span.words) != 1:
        return False
    canonical_word = span.words[0]
    caption_key = _loose_gurmukhi_key(caption_word)
    canonical_key = _loose_gurmukhi_key(canonical_word)
    if not caption_key or not canonical_key:
        return False
    if caption_key[0] != canonical_key[0]:
        return False
    return SequenceMatcher(None, caption_word, canonical_word).ratio() >= 0.72


def _best_context_span(
    caption_word: str,
    tokens: Sequence[CaptionToken],
    token_index: int,
    spans: Sequence[CanonicalTokenSpan],
    spans_by_start: dict[int, tuple[CanonicalTokenSpan, ...]],
    spans_by_end: dict[int, tuple[CanonicalTokenSpan, ...]],
    spans_by_line: dict[str, tuple[CanonicalTokenSpan, ...]],
    spans_by_initial: dict[str, tuple[CanonicalTokenSpan, ...]],
    positions: Sequence[CanonicalWordPosition],
    *,
    last_position: CanonicalWordPosition | None,
    last_token: CaptionToken | None,
    current_token: CaptionToken,
    min_confidence: float,
) -> tuple[CanonicalTokenSpan, float, str] | None:
    candidates: list[tuple[CanonicalTokenSpan, float, str, float, float, float, float, float]] = []
    candidate_spans = _candidate_context_spans(
        caption_word,
        spans,
        spans_by_start,
        spans_by_line,
        spans_by_initial,
        positions,
        last_position=last_position,
    )
    for span in candidate_spans:
        if len(span.words) > 1 and _next_token_repeats_span_tail(tokens, token_index, span):
            continue
        if len(span.words) > 1 and _caption_matches_span_tail(caption_word, span):
            continue
        base = _caption_to_span_similarity(caption_word, span)
        if base < 0.18:
            continue
        previous = _previous_span_context_score(tokens, token_index, spans_by_end, span)
        future = _future_span_context_score(tokens, token_index, spans_by_start, span)
        continuity = _span_continuity_bonus(span, last_position)
        repeat_restart = _span_repeat_restart_context(span, last_position, future=future)
        time_adjustment, time_context = _span_time_locality_adjustment(
            span,
            last_position=last_position,
            last_token=last_token,
            current_token=current_token,
            base_similarity=base,
        )
        local_context_value = max(time_context, repeat_restart)
        score = max(
            0.0,
            min(
                0.99,
                (0.56 * base)
                + (0.20 * future)
                + (0.12 * previous)
                + continuity
                + time_adjustment
                + (0.50 * repeat_restart),
            ),
        )
        reason = _span_alignment_reason(caption_word, span, base, previous, future, last_position)
        candidates.append((span, score, reason, base, previous, future, local_context_value, repeat_restart))

    if not candidates:
        return None
    ranked_candidates = sorted(
        candidates,
        key=lambda item: (
            item[1],
            item[3],
            item[6],
            -item[0].position_start_id,
        ),
        reverse=True,
    )
    for span, score, reason, base, previous, future, time_context, repeat_restart in ranked_candidates:
        context = max(previous, future)
        local_context = max(context, time_context)
        is_continuation = (
            last_position is not None
            and span.position_start_id == last_position.position_id + 1
        )
        bridged_span = _span_expanded_over_forward_gap(span, positions, last_position)
        if (
            bridged_span is not span
            and 0.28 <= base < 0.82
            and score >= 0.45
            and context >= 0.35
            and local_context >= 0.60
        ):
            return bridged_span, max(score, min_confidence), reason
        if (
            len(span.words) > 1
            and (
                _looks_like_merged_negative_arrival(_loose_gurmukhi_key(caption_word), span)
                or base >= 0.72
                or (base >= 0.55 and score >= 0.55 and local_context >= 0.75)
            )
            and local_context >= 0.45
        ):
            return span, max(score, min_confidence), reason
        if len(span.words) > 1:
            continue
        if repeat_restart >= 0.70 and base >= 0.42 and score >= 0.60:
            return span, max(score, min_confidence), reason
        if base >= 0.82:
            return span, max(score, min_confidence), reason
        if is_continuation and base >= 0.30 and local_context >= 0.45:
            return span, max(score, min_confidence), reason
        if (
            is_continuation
            and base >= 0.18
            and score >= 0.48
            and local_context >= 0.85
            and (
                future >= 0.25
                or (
                    previous >= 0.60
                    and _short_caption_matches_expected_word(caption_word, span)
                )
            )
        ):
            return span, max(score, min_confidence), reason
        if score >= min_confidence and base >= 0.42:
            return span, score, reason
    return None


def _candidate_context_spans(
    caption_word: str,
    spans: Sequence[CanonicalTokenSpan],
    spans_by_start: dict[int, tuple[CanonicalTokenSpan, ...]],
    spans_by_line: dict[str, tuple[CanonicalTokenSpan, ...]],
    spans_by_initial: dict[str, tuple[CanonicalTokenSpan, ...]],
    positions: Sequence[CanonicalWordPosition],
    *,
    last_position: CanonicalWordPosition | None,
) -> tuple[CanonicalTokenSpan, ...]:
    if len(spans) <= 180:
        return tuple(spans)

    candidates: dict[tuple[int, int], CanonicalTokenSpan] = {}

    def add(candidate_spans: Sequence[CanonicalTokenSpan]) -> None:
        for candidate_span in candidate_spans:
            candidates[(candidate_span.position_start_id, candidate_span.position_end_id)] = candidate_span

    key = _loose_gurmukhi_key(caption_word)
    if key:
        initials = {key[0], *_dental_initial_alternates(key[0])}
        for initial in initials:
            add(spans_by_initial.get(initial, ()))

    if last_position is not None:
        for position_id in range(
            max(0, last_position.position_id - 8),
            min(len(positions), last_position.position_id + 28),
        ):
            add(spans_by_start.get(position_id, ()))
        add(spans_by_line.get(last_position.line_id, ()))

    return tuple(candidates.values()) if candidates else tuple(spans)


def _dental_initial_alternates(initial: str) -> tuple[str, ...]:
    alternates = {
        "ਤ": ("ਦ",),
        "ਦ": ("ਤ",),
    }
    return alternates.get(initial, ())


def _span_repeat_restart_context(
    span: CanonicalTokenSpan,
    last_position: CanonicalWordPosition | None,
    *,
    future: float,
) -> float:
    if last_position is None:
        return 0.0
    if span.line_id != last_position.line_id:
        return 0.0
    if span.word_start > last_position.word_index - 3:
        return 0.0
    if future < 0.45:
        return 0.0
    return min(1.0, future + 0.20)


def _caption_matches_span_tail(caption_word: str, span: CanonicalTokenSpan) -> bool:
    if len(span.words) < 2:
        return False
    tail_span = CanonicalTokenSpan(
        position_start_id=span.position_end_id - 1,
        position_end_id=span.position_end_id,
        shabad_id=span.shabad_id,
        line_id=span.line_id,
        line_order=span.line_order,
        word_start=span.word_end - 1,
        word_end=span.word_end,
        words=(span.words[-1],),
        akhar_units=tuple(tokenize_akhar_units(span.words[-1])),
    )
    return _caption_to_span_similarity(caption_word, tail_span) >= 0.92


def _short_caption_matches_expected_word(caption_word: str, span: CanonicalTokenSpan) -> bool:
    if len(span.words) != 1:
        return False
    caption_key = _loose_gurmukhi_key(caption_word)
    canonical_key = _loose_gurmukhi_key(span.words[0])
    if not caption_key or not canonical_key or len(caption_key) > 2:
        return False
    if canonical_key.startswith(caption_key):
        return True
    dental_pairs = {("ਤ", "ਦ"), ("ਦ", "ਤ")}
    return (
        len(caption_key) == 1
        and len(canonical_key) >= 1
        and (caption_key[0], canonical_key[0]) in dental_pairs
    )


def _span_expanded_over_forward_gap(
    span: CanonicalTokenSpan,
    positions: Sequence[CanonicalWordPosition],
    last_position: CanonicalWordPosition | None,
) -> CanonicalTokenSpan:
    if last_position is None:
        return span
    gap_words = span.position_start_id - last_position.position_id - 1
    if gap_words <= 0 or gap_words > 2:
        return span
    expanded_start = last_position.position_id + 1
    expanded_positions = positions[expanded_start : span.position_end_id]
    if not expanded_positions:
        return span
    if any(position.line_id != span.line_id for position in expanded_positions):
        return span
    words = tuple(position.word for position in expanded_positions)
    return CanonicalTokenSpan(
        position_start_id=expanded_start,
        position_end_id=span.position_end_id,
        shabad_id=span.shabad_id,
        line_id=span.line_id,
        line_order=span.line_order,
        word_start=expanded_positions[0].word_index,
        word_end=expanded_positions[-1].word_index + 1,
        words=words,
        akhar_units=tuple(tokenize_akhar_units(" ".join(words))),
    )


def _span_time_locality_adjustment(
    span: CanonicalTokenSpan,
    *,
    last_position: CanonicalWordPosition | None,
    last_token: CaptionToken | None,
    current_token: CaptionToken,
    base_similarity: float,
) -> tuple[float, float]:
    if last_position is None or last_token is None:
        return 0.0, 0.0

    elapsed_ms = max(0, current_token.start_ms - last_token.start_ms)
    gap_ms = max(0, current_token.start_ms - last_token.end_ms)
    quickness = max(0.0, 1.0 - (gap_ms / 4200.0))
    expected_advance = max(1, round(elapsed_ms / 700.0))
    expected_position = last_position.position_id + expected_advance
    next_position = last_position.position_id + 1
    previous_position = last_position.position_id - 1
    locality_anchors = [next_position, expected_position]
    if span.position_start_id == previous_position:
        locality_anchors.append(previous_position)
    distance = min(abs(span.position_start_id - anchor) for anchor in locality_anchors)
    tolerance = 1.0 + min(6.0, elapsed_ms / 700.0)
    local_context = max(0.0, 1.0 - (distance / tolerance))
    if span.position_start_id == last_position.position_id:
        local_context = 0.0
    elif span.position_start_id == previous_position and base_similarity < 0.86:
        local_context = 0.0
    elif span.line_id == last_position.line_id and span.position_start_id in {
        previous_position,
        next_position,
    }:
        local_context = max(local_context, 0.84)
    if span.position_start_id == next_position:
        local_context = 1.0

    bonus = 0.18 * local_context * quickness
    far_penalty = 0.0
    if quickness > 0.0 and span.position_start_id == last_position.position_id:
        far_penalty -= 0.08 * quickness
    if quickness > 0.0 and span.position_start_id < last_position.position_id and base_similarity < 0.86:
        far_penalty -= 0.06 * quickness
    if quickness > 0.0 and distance > 4:
        far_penalty -= 0.16 * quickness * min(1.0, (distance - 4) / 10.0)
    if quickness > 0.0 and span.position_start_id < last_position.position_id - 1:
        far_penalty -= 0.08 * quickness
    return bonus + far_penalty, local_context


def _caption_to_span_similarity(caption_word: str, span: CanonicalTokenSpan) -> float:
    canonical_text = "".join(span.words)
    if caption_word == canonical_text or caption_word == " ".join(span.words):
        return 1.0
    caption_key = _loose_gurmukhi_key(caption_word)
    canonical_key = _loose_gurmukhi_key(canonical_text)
    loose_score = SequenceMatcher(None, caption_key, canonical_key).ratio() if caption_key else 0.0
    caption_speech_key = _speech_vote_key(caption_word)
    canonical_speech_key = _speech_vote_key(canonical_text)
    speech_score = (
        0.80
        if len(caption_speech_key) >= 2
        and caption_speech_key == canonical_speech_key
        else 0.0
    )
    char_score = SequenceMatcher(None, caption_word, canonical_text).ratio()
    caption_akhar = Counter(tokenize_akhar_units(caption_word))
    canonical_akhar = Counter(span.akhar_units)
    if caption_akhar and canonical_akhar:
        overlap = sum((caption_akhar & canonical_akhar).values())
        akhar_score = (2 * overlap) / (sum(caption_akhar.values()) + sum(canonical_akhar.values()))
    else:
        akhar_score = 0.0
    score = max(
        loose_score,
        speech_score,
        (0.45 * char_score) + (0.35 * loose_score) + (0.20 * akhar_score),
    )
    if _looks_like_merged_negative_arrival(caption_key, span):
        score = max(score, 0.68)
    return min(score, 1.0)


def _loose_gurmukhi_key(text: str) -> str:
    key = normalize_model_gurmukhi(text)
    has_pair_r_cluster = "੍ਰ" in key
    replacements = {
        "ੵ": "ਿ",
        "ੑ": "",
        "਼": "",
        "੍": "",
        "ੁ": "",
        "ੂ": "",
        "ੇ": "",
        "ੈ": "",
        "ੋ": "",
        "ੌ": "",
        "ੰ": "",
        "ਂ": "",
        "ੱ": "",
        "ਉ": "ਓ",
        "ਊ": "ਓ",
        "ਯ": "ਇ",
        "ਭ": "ਬ",
        "ਏ": "ਇ",
        "ਈ": "ਇ",
        "ਆ": "ਅ",
        "ਐ": "ਅ",
        "ਔ": "ਅ",
    }
    for source, target in replacements.items():
        key = key.replace(source, target)
    if has_pair_r_cluster:
        key = key.replace("ਪ", "ਬ")
    return "".join(key.split())


def _looks_like_merged_negative_arrival(caption_key: str, span: CanonicalTokenSpan) -> bool:
    canonical_key = [_loose_gurmukhi_key(word) for word in span.words]
    return (
        len(canonical_key) == 2
        and canonical_key[0] == "ਨ"
        and canonical_key[1].startswith("ਅ")
        and caption_key.startswith("ਨ")
        and caption_key.endswith("ਓ")
    )


def _next_token_repeats_span_tail(
    tokens: Sequence[CaptionToken],
    token_index: int,
    span: CanonicalTokenSpan,
) -> bool:
    if len(span.words) < 2 or token_index + 1 >= len(tokens):
        return False
    next_word = tokens[token_index + 1].normalized_text
    if not next_word:
        return False
    tail_span = CanonicalTokenSpan(
        position_start_id=span.position_end_id - 1,
        position_end_id=span.position_end_id,
        shabad_id=span.shabad_id,
        line_id=span.line_id,
        line_order=span.line_order,
        word_start=span.word_end - 1,
        word_end=span.word_end,
        words=(span.words[-1],),
        akhar_units=tuple(tokenize_akhar_units(span.words[-1])),
    )
    return _caption_to_span_similarity(next_word, tail_span) >= 0.78


def _previous_span_context_score(
    tokens: Sequence[CaptionToken],
    token_index: int,
    spans_by_end: dict[int, tuple[CanonicalTokenSpan, ...]],
    span: CanonicalTokenSpan,
    *,
    limit: int = 3,
) -> float:
    scores: list[float] = []
    canonical_cursor = span.position_start_id
    for previous_token in reversed(tokens[max(0, token_index - limit) : token_index]):
        if canonical_cursor <= 0:
            break
        if not previous_token.normalized_text:
            continue
        candidate = _best_span_ending_at(
            spans_by_end,
            canonical_cursor,
            previous_token.normalized_text,
        )
        if candidate is None or candidate[1] < 0.30:
            continue
        scores.append(candidate[1])
        canonical_cursor = candidate[0].position_start_id
    return _context_score(scores, limit)


def _future_span_context_score(
    tokens: Sequence[CaptionToken],
    token_index: int,
    spans_by_start: dict[int, tuple[CanonicalTokenSpan, ...]],
    span: CanonicalTokenSpan,
    *,
    limit: int = 5,
) -> float:
    scores: list[float] = []
    canonical_cursor = span.position_end_id
    for future_token in tokens[token_index + 1 : token_index + 1 + limit]:
        if not future_token.normalized_text:
            continue
        candidate = _best_span_starting_at(
            spans_by_start,
            canonical_cursor,
            future_token.normalized_text,
        )
        if candidate is None or candidate[1] < 0.30:
            continue
        scores.append(candidate[1])
        canonical_cursor = candidate[0].position_end_id
    return _context_score(scores, limit)


def _best_span_starting_at(
    spans_by_start: dict[int, tuple[CanonicalTokenSpan, ...]],
    position_id: int,
    caption_word: str,
) -> tuple[CanonicalTokenSpan, float] | None:
    candidates = [
        (span, _caption_to_span_similarity(caption_word, span))
        for span in spans_by_start.get(position_id, ())
    ]
    return max(candidates, key=lambda item: item[1], default=None)


def _best_span_ending_at(
    spans_by_end: dict[int, tuple[CanonicalTokenSpan, ...]],
    position_id: int,
    caption_word: str,
) -> tuple[CanonicalTokenSpan, float] | None:
    candidates = [
        (span, _caption_to_span_similarity(caption_word, span))
        for span in spans_by_end.get(position_id, ())
    ]
    return max(candidates, key=lambda item: item[1], default=None)


def _context_score(scores: Sequence[float], limit: int) -> float:
    if not scores:
        return 0.0
    coverage = min(1.0, len(scores) / max(1, min(limit, 3)))
    return (sum(scores) / len(scores)) * coverage


def _span_continuity_bonus(
    span: CanonicalTokenSpan,
    last_position: CanonicalWordPosition | None,
) -> float:
    if last_position is None:
        return 0.0
    if span.position_start_id == last_position.position_id + 1:
        return 0.10
    if span.position_start_id > last_position.position_id:
        distance = span.position_start_id - last_position.position_id
        return max(0.0, 0.06 - (0.01 * min(distance, 6)))
    return 0.02


def _span_alignment_reason(
    caption_word: str,
    span: CanonicalTokenSpan,
    base: float,
    previous: float,
    future: float,
    last_position: CanonicalWordPosition | None,
) -> str:
    if len(span.words) > 1:
        return "caption_token_to_canonical_word_span"
    if caption_word == span.words[0]:
        if last_position is not None and span.position_start_id == last_position.position_id + 1:
            return "next_canonical_word"
        return "exact_word_anchor"
    if base >= 0.82:
        return "orthographic_variant_in_shabad"
    if max(previous, future) >= 0.45:
        return "contextual_shabad_phrase_match"
    return "fuzzy_shabad_word_match"


def _best_neighbor_position(
    caption_word: str,
    positions: Sequence[CanonicalWordPosition],
    *,
    last_position: CanonicalWordPosition | None,
) -> tuple[CanonicalWordPosition, float, str] | None:
    if last_position is None:
        return None
    index = last_position.position_id + 1
    if index >= len(positions):
        return None
    position = positions[index]
    if position.shabad_id != last_position.shabad_id:
        return None
    similarity = _word_similarity(caption_word, position)
    if similarity < DEFAULT_MIN_CORRECTION_SIMILARITY:
        return None
    confidence = max(0.0, min(0.99, 0.48 + (0.46 * similarity) + 0.05))
    return position, confidence, "corrected_to_next_canonical_word"


def _is_next_position(
    last_position: CanonicalWordPosition | None,
    position: CanonicalWordPosition,
) -> bool:
    return (
        last_position is not None
        and position.shabad_id == last_position.shabad_id
        and position.position_id == last_position.position_id + 1
    )


def _nearest_exact_position(
    candidates: Sequence[CanonicalWordPosition],
    positions: Sequence[CanonicalWordPosition],
    *,
    last_position: CanonicalWordPosition | None,
    future_words: Sequence[str] = (),
) -> CanonicalWordPosition | None:
    if not candidates:
        return None
    if last_position is None:
        return max(
            candidates,
            key=lambda position: (
                _sequence_context_score(future_words, positions, position),
                -position.position_id,
            ),
        )
    same_shabad = [position for position in candidates if position.shabad_id == last_position.shabad_id]
    scoped = same_shabad or list(candidates)
    after = [position for position in scoped if position.position_id >= last_position.position_id]
    scoped = after or scoped
    return max(
        scoped,
        key=lambda position: (
            _sequence_context_score(future_words, positions, position),
            -abs(position.position_id - last_position.position_id),
        ),
    )


def _future_caption_words(
    tokens: Sequence[CaptionToken],
    token_index: int,
    *,
    limit: int = 5,
) -> tuple[str, ...]:
    words: list[str] = []
    for token in tokens[token_index : token_index + limit]:
        if not token.normalized_text:
            break
        words.append(token.normalized_text)
    return tuple(words)


def _sequence_context_score(
    caption_words: Sequence[str],
    positions: Sequence[CanonicalWordPosition],
    start_position: CanonicalWordPosition,
) -> float:
    if not caption_words:
        return 0.0
    scores: list[float] = []
    for offset, caption_word in enumerate(caption_words):
        index = start_position.position_id + offset
        if index >= len(positions):
            break
        position = positions[index]
        if position.shabad_id != start_position.shabad_id:
            break
        scores.append(_word_similarity(caption_word, position))
    if not scores:
        return 0.0
    coverage = len(scores) / len(caption_words)
    return (sum(scores) / len(scores)) * coverage


def _word_similarity(caption_word: str, position: CanonicalWordPosition) -> float:
    if caption_word == position.word:
        return 1.0
    caption_akhar = Counter(tokenize_akhar_units(caption_word))
    canonical_akhar = Counter(position.akhar_units)
    if caption_akhar and canonical_akhar:
        overlap = sum((caption_akhar & canonical_akhar).values())
        akhar_score = (2 * overlap) / (sum(caption_akhar.values()) + sum(canonical_akhar.values()))
    else:
        akhar_score = 0.0
    char_score = SequenceMatcher(None, caption_word, position.word).ratio()
    return (0.65 * char_score) + (0.35 * akhar_score)


def _token_position_proposal(
    token: CaptionToken,
    position: CanonicalWordPosition,
    *,
    status: str,
    confidence: float,
    reason: str,
) -> AlignmentProposal:
    return AlignmentProposal(
        proposal_id=f"{token.video_id}:{status}:{token.token_index:06d}",
        source_type=SOURCE_TYPE,
        video_id=token.video_id,
        caption_language=token.language,
        status=status,
        token_start_index=token.token_index,
        token_end_index=token.token_index + 1,
        token_start_ms=token.start_ms,
        token_end_ms=token.end_ms,
        source_token_ids=(token.token_id,),
        raw_caption_words=(token.token_text,),
        normalized_caption_words=(token.normalized_text,),
        candidate_shabad_id=position.shabad_id,
        candidate_line_id=position.line_id,
        line_order=position.line_order,
        word_start_index=position.word_index,
        word_end_index=position.word_index + 1,
        confidence=confidence,
        alignment_reason=reason,
        canonical_words=(position.word,),
    )


def _token_span_proposal(
    token: CaptionToken,
    span: CanonicalTokenSpan,
    *,
    status: str,
    confidence: float,
    reason: str,
) -> AlignmentProposal:
    return AlignmentProposal(
        proposal_id=f"{token.video_id}:{status}:{token.token_index:06d}",
        source_type=SOURCE_TYPE,
        video_id=token.video_id,
        caption_language=token.language,
        status=status,
        token_start_index=token.token_index,
        token_end_index=token.token_index + 1,
        token_start_ms=token.start_ms,
        token_end_ms=token.end_ms,
        source_token_ids=(token.token_id,),
        raw_caption_words=(token.token_text,),
        normalized_caption_words=(token.normalized_text,),
        candidate_shabad_id=span.shabad_id,
        candidate_line_id=span.line_id,
        line_order=span.line_order,
        word_start_index=span.word_start,
        word_end_index=span.word_end,
        confidence=confidence,
        alignment_reason=reason,
        canonical_words=span.words,
    )


def _unresolved_token_proposal(token: CaptionToken) -> AlignmentProposal:
    return AlignmentProposal(
        proposal_id=f"{token.video_id}:unresolved:{token.token_index:06d}",
        source_type=SOURCE_TYPE,
        video_id=token.video_id,
        caption_language=token.language,
        status="unresolved",
        token_start_index=token.token_index,
        token_end_index=token.token_index + 1,
        token_start_ms=token.start_ms,
        token_end_ms=token.end_ms,
        source_token_ids=(token.token_id,),
        raw_caption_words=(token.token_text,),
        normalized_caption_words=(token.normalized_text,) if token.normalized_text else (),
        candidate_shabad_id="",
        candidate_line_id="",
        line_order=None,
        word_start_index=None,
        word_end_index=None,
        confidence=0.0,
        alignment_reason="unresolved_no_sequence_match",
        canonical_words=(),
    )


def _dominant_shabad_from_existing_summary(
    output_dir: Path,
    records: Sequence[GurmukhiUnitRecord],
) -> tuple[str, dict[str, int]]:
    path = output_dir / "summary.json"
    if not path.exists():
        return "", {}
    try:
        summary = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return "", {}
    if not isinstance(summary, dict):
        return "", {}
    valid_shabad_ids = {record.shabad_id for record in records}
    shabad_id = str(summary.get("dominant_shabad_id") or "")
    if shabad_id not in valid_shabad_ids:
        return "", {}

    counts: dict[str, int] = {}
    raw_counts = summary.get("shabad_vote_counts", {})
    if isinstance(raw_counts, dict):
        for raw_shabad_id, raw_count in raw_counts.items():
            candidate_id = str(raw_shabad_id)
            if candidate_id not in valid_shabad_ids:
                continue
            try:
                count = int(float(raw_count))
            except (TypeError, ValueError):
                continue
            if count > 0:
                counts[candidate_id] = count
    if shabad_id not in counts:
        fallback_count = _int_or_default(
            summary.get("safe_training_proposal_count")
            or summary.get("reviewable_proposal_count")
            or summary.get("caption_token_count"),
            1,
        )
        counts[shabad_id] = max(1, fallback_count)
    return shabad_id, dict(sorted(counts.items(), key=lambda item: (-item[1], item[0]))[:25])


def _infer_dominant_shabad_from_caption_tokens(
    tokens: Sequence[CaptionToken],
    records: Sequence[GurmukhiUnitRecord],
) -> tuple[str, dict[str, int]]:
    return _infer_dominant_shabad_from_caption_tokens_with_index(
        tokens,
        _caption_shabad_vote_index(records),
    )


def _caption_shabad_vote_index(records: Sequence[GurmukhiUnitRecord]) -> ShabadVoteIndex:
    positions = _canonical_word_positions(records)
    exact_word_index: dict[str, set[str]] = defaultdict(set)
    loose_word_index: dict[str, set[str]] = defaultdict(set)
    speech_word_index: dict[str, set[str]] = defaultdict(set)
    exact_pair_index: dict[tuple[str, str], set[str]] = defaultdict(set)
    loose_pair_index: dict[tuple[str, str], set[str]] = defaultdict(set)
    speech_pair_index: dict[tuple[str, str], set[str]] = defaultdict(set)
    for position in positions:
        exact_word_index[position.word].add(position.shabad_id)
        loose_key = _loose_gurmukhi_key(position.word)
        if loose_key:
            loose_word_index[loose_key].add(position.shabad_id)
        speech_key = _speech_vote_key(position.word)
        if speech_key:
            speech_word_index[speech_key].add(position.shabad_id)
    for position, next_position in zip(positions, positions[1:]):
        if position.shabad_id != next_position.shabad_id:
            continue
        exact_pair_index[(position.word, next_position.word)].add(position.shabad_id)
        loose_pair = (
            _loose_gurmukhi_key(position.word),
            _loose_gurmukhi_key(next_position.word),
        )
        if all(loose_pair):
            loose_pair_index[loose_pair].add(position.shabad_id)
        speech_pair = (
            _speech_vote_key(position.word),
            _speech_vote_key(next_position.word),
        )
        if all(speech_pair):
            speech_pair_index[speech_pair].add(position.shabad_id)

    return ShabadVoteIndex(
        exact_word_index={word: frozenset(ids) for word, ids in exact_word_index.items()},
        loose_word_index={word: frozenset(ids) for word, ids in loose_word_index.items()},
        speech_word_index={word: frozenset(ids) for word, ids in speech_word_index.items()},
        exact_pair_index={pair: frozenset(ids) for pair, ids in exact_pair_index.items()},
        loose_pair_index={pair: frozenset(ids) for pair, ids in loose_pair_index.items()},
        speech_pair_index={pair: frozenset(ids) for pair, ids in speech_pair_index.items()},
    )


def _infer_dominant_shabad_from_caption_tokens_with_index(
    tokens: Sequence[CaptionToken],
    vote_index: ShabadVoteIndex,
) -> tuple[str, dict[str, int]]:
    if not tokens or not vote_index.exact_word_index:
        return "", {}

    scores: defaultdict[str, float] = defaultdict(float)
    for language_tokens in _caption_tokens_by_language(tokens).values():
        previous_word = ""
        previous_key = ""
        for token in language_tokens:
            word = token.normalized_text
            if not word:
                previous_word = ""
                previous_key = ""
                continue
            exact_matches = vote_index.exact_word_index.get(word, frozenset())
            if exact_matches:
                _add_shabad_vote_scores(scores, exact_matches, 1.0)
            else:
                loose_key = _loose_gurmukhi_key(word)
                loose_matches = vote_index.loose_word_index.get(loose_key, frozenset())
                if loose_matches:
                    _add_shabad_vote_scores(scores, loose_matches, 0.58)
                else:
                    _add_shabad_vote_scores(
                        scores,
                        vote_index.speech_word_index.get(_speech_vote_key(word), frozenset()),
                        0.34,
                    )

            loose_key = _loose_gurmukhi_key(word)
            if previous_word:
                exact_pair = vote_index.exact_pair_index.get((previous_word, word), frozenset())
                if exact_pair:
                    _add_shabad_vote_scores(scores, exact_pair, 4.0)
                elif previous_key and loose_key:
                    loose_pair_matches = vote_index.loose_pair_index.get(
                        (previous_key, loose_key),
                        frozenset(),
                    )
                    if loose_pair_matches:
                        _add_shabad_vote_scores(scores, loose_pair_matches, 2.2)
                    else:
                        speech_pair = (
                            _speech_vote_key(previous_word),
                            _speech_vote_key(word),
                        )
                        _add_shabad_vote_scores(
                            scores,
                            vote_index.speech_pair_index.get(speech_pair, frozenset()),
                            1.45,
                        )
            previous_word = word
            previous_key = loose_key

    ranked = sorted(scores.items(), key=lambda item: (-item[1], item[0]))
    if not ranked or ranked[0][1] < 1.0:
        return "", {}
    vote_counts = {
        shabad_id: max(1, int(round(score * 1000)))
        for shabad_id, score in ranked[:25]
    }
    return ranked[0][0], vote_counts


def _speech_vote_key(text: str) -> str:
    key = _loose_gurmukhi_key(text)
    for mark in ("ਾ", "ਿ", "ੀ"):
        key = key.replace(mark, "")
    if len(key) > 2 and key.endswith("ਹ"):
        key = key[:-1]
    if len(key) > 2:
        key = key[0] + key[1:].replace("ਇ", "")
    return key


def _add_shabad_vote_scores(
    scores: defaultdict[str, float],
    shabad_ids: frozenset[str],
    base_weight: float,
) -> None:
    if not shabad_ids:
        return
    weight = base_weight / math.sqrt(len(shabad_ids))
    if weight < 0.01:
        return
    for shabad_id in shabad_ids:
        scores[shabad_id] += weight


def _should_use_local_shabad_windows(
    tokens: Sequence[CaptionToken],
    shabad_vote_counts: dict[str, int],
) -> bool:
    if len(tokens) < DEFAULT_LOCAL_SHABAD_MIN_TOKEN_COUNT:
        return False
    if _caption_token_time_span_ms(tokens) < DEFAULT_LOCAL_SHABAD_MIN_DURATION_MS:
        return False
    if not shabad_vote_counts:
        return True

    ranked = sorted(shabad_vote_counts.items(), key=lambda item: (-item[1], item[0]))
    if len(ranked) < 2:
        return False
    top = ranked[0][1]
    second = ranked[1][1]
    if top <= 0:
        return False
    top_share = top / max(1, sum(count for _shabad_id, count in ranked))
    return (second / top) >= 0.30 or top_share <= 0.70


def _caption_token_time_span_ms(tokens: Sequence[CaptionToken]) -> int:
    if not tokens:
        return 0
    starts = [token.start_ms for token in tokens]
    ends = [token.end_ms for token in tokens]
    return max(ends) - min(starts)


def _local_shabad_token_groups(
    tokens: Sequence[CaptionToken],
    vote_index: ShabadVoteIndex,
    *,
    window_ms: int,
) -> tuple[tuple[str, tuple[CaptionToken, ...]], ...]:
    windows = _caption_token_time_windows(tokens, window_ms=window_ms)
    inferred_windows = [
        inferred
        for window_tokens in windows
        for inferred in _infer_local_shabad_windows(
            window_tokens,
            vote_index,
            window_ms=window_ms,
        )
    ]
    groups: list[tuple[str, tuple[CaptionToken, ...]]] = []
    current_shabad_id: str | None = None
    current_tokens: list[CaptionToken] = []
    for shabad_id, window_tokens in inferred_windows:
        if current_shabad_id is None:
            current_shabad_id = shabad_id
            current_tokens = list(window_tokens)
            continue
        if shabad_id == current_shabad_id:
            current_tokens.extend(window_tokens)
            continue
        groups.append((current_shabad_id, tuple(current_tokens)))
        current_shabad_id = shabad_id
        current_tokens = list(window_tokens)
    if current_shabad_id is not None:
        groups.append((current_shabad_id, tuple(current_tokens)))
    return tuple(groups)


def _infer_local_shabad_windows(
    tokens: Sequence[CaptionToken],
    vote_index: ShabadVoteIndex,
    *,
    window_ms: int,
    fallback_shabad_id: str = "",
) -> tuple[tuple[str, tuple[CaptionToken, ...]], ...]:
    window_tokens = tuple(tokens)
    shabad_id, vote_counts = _infer_dominant_shabad_from_caption_tokens_with_index(
        window_tokens,
        vote_index,
    )
    decisive = _dominant_vote_is_decisive(vote_counts)
    should_split = (
        window_ms > DEFAULT_LOCAL_SHABAD_MIN_WINDOW_MS
        and (not decisive or _dominant_vote_is_mixed(vote_counts))
    )
    if should_split:
        next_window_ms = max(
            DEFAULT_LOCAL_SHABAD_MIN_WINDOW_MS,
            window_ms // 3 if window_ms > 60_000 else window_ms // 2,
        )
        subwindows = _caption_token_time_windows(
            window_tokens,
            window_ms=next_window_ms,
        )
        if len(subwindows) > 1:
            return tuple(
                inferred
                for subwindow_tokens in subwindows
                for inferred in _infer_local_shabad_windows(
                    subwindow_tokens,
                    vote_index,
                    window_ms=next_window_ms,
                    fallback_shabad_id=(
                        shabad_id if decisive else fallback_shabad_id
                    ),
                )
            )
    return ((shabad_id if decisive else fallback_shabad_id, window_tokens),)


def _caption_token_time_windows(
    tokens: Sequence[CaptionToken],
    *,
    window_ms: int,
) -> tuple[tuple[CaptionToken, ...], ...]:
    if not tokens:
        return ()
    sorted_tokens = sorted(tokens, key=lambda token: (token.start_ms, token.token_index))
    effective_window_ms = max(1, window_ms)
    windows: list[tuple[CaptionToken, ...]] = []
    current_bucket = sorted_tokens[0].start_ms // effective_window_ms
    current_tokens: list[CaptionToken] = []
    for token in sorted_tokens:
        bucket = token.start_ms // effective_window_ms
        if bucket != current_bucket and current_tokens:
            windows.append(tuple(current_tokens))
            current_tokens = []
            current_bucket = bucket
        current_tokens.append(token)
    if current_tokens:
        windows.append(tuple(current_tokens))
    return tuple(windows)


def _dominant_vote_is_decisive(shabad_vote_counts: dict[str, int]) -> bool:
    ranked = sorted(shabad_vote_counts.items(), key=lambda item: (-item[1], item[0]))
    if not ranked:
        return False
    top = ranked[0][1]
    if top < DEFAULT_LOCAL_SHABAD_MIN_TOP_VOTE:
        return False
    if len(ranked) < 2:
        return True
    second = ranked[1][1]
    if second <= 0:
        return True
    if (
        (top / second) >= DEFAULT_LOCAL_SHABAD_MIN_TOP_RATIO
        or top - second >= DEFAULT_LOCAL_SHABAD_MIN_TOP_MARGIN
    ):
        return True

    # SGGS contains duplicate canonical presentations of some bani. They receive
    # nearly identical votes, so judge the leading cluster against the next
    # genuinely different candidate instead of treating the duplicate as doubt.
    if len(ranked) < 3:
        return (top / second) <= DEFAULT_LOCAL_SHABAD_EQUIVALENT_TOP_RATIO
    third = ranked[2][1]
    return (
        (top / second) <= DEFAULT_LOCAL_SHABAD_EQUIVALENT_TOP_RATIO
        and third > 0
        and (
            (second / third) >= DEFAULT_LOCAL_SHABAD_CLUSTER_THIRD_RATIO
            or second - third >= DEFAULT_LOCAL_SHABAD_MIN_TOP_MARGIN
        )
    )


def _dominant_vote_is_mixed(shabad_vote_counts: dict[str, int]) -> bool:
    ranked = sorted(shabad_vote_counts.items(), key=lambda item: (-item[1], item[0]))
    if len(ranked) < 2 or ranked[0][1] <= 0:
        return False
    return (
        ranked[1][1] / ranked[0][1]
        >= DEFAULT_LOCAL_SHABAD_SPLIT_SECONDARY_RATIO
    )


def _shabad_vote_counts(proposals: Sequence[AlignmentProposal]) -> dict[str, int]:
    counts: Counter[str] = Counter()
    for proposal in proposals:
        if not proposal_is_training_safe(proposal):
            continue
        if proposal.candidate_shabad_id:
            counts[proposal.candidate_shabad_id] += 1
    return dict(sorted(counts.items(), key=lambda item: (-item[1], item[0])))


def _dominant_shabad_id(shabad_vote_counts: dict[str, int]) -> str:
    if not shabad_vote_counts:
        return ""
    return next(iter(shabad_vote_counts))


def _summary_payload(
    *,
    url: str,
    video_id: str,
    title: str,
    output_dir: Path,
    audio_path: Path,
    caption_paths: Sequence[Path],
    tokens: Sequence[CaptionToken],
    proposals: Sequence[AlignmentProposal],
    recording_id: str,
    min_confidence: float,
    dominant_shabad_id: str,
    dominant_shabad_source: str,
    shabad_vote_counts: dict[str, int],
    sanitizer_mode: str = "dominant_shabad_context_span",
    duplicate_caption_token_count: int = 0,
    source_context: dict[str, Any] | None = None,
) -> dict[str, Any]:
    safe = [proposal for proposal in proposals if proposal_is_training_safe(proposal)]
    review_only = [proposal for proposal in proposals if proposal_is_review_only(proposal)]
    reviewable = [proposal for proposal in proposals if proposal_is_reviewable(proposal)]
    unresolved = [proposal for proposal in proposals if proposal.status == "unresolved"]
    token_counts = Counter(token.language for token in tokens)
    proposal_counts = Counter(proposal.status for proposal in proposals)
    review_tier_counts = Counter(proposal_review_tier(proposal) for proposal in proposals)
    return {
        "source_type": SOURCE_TYPE,
        "source_context": source_context or {},
        "url": url,
        "video_id": video_id,
        "title": title,
        "recording_id": recording_id,
        "output_dir": str(output_dir),
        "audio_path": str(audio_path),
        "caption_paths": [str(path) for path in caption_paths],
        "caption_token_count": len(tokens),
        "duplicate_caption_token_count": duplicate_caption_token_count,
        "caption_token_count_by_language": dict(sorted(token_counts.items())),
        "proposal_count": len(proposals),
        "proposal_count_by_status": dict(sorted(proposal_counts.items())),
        "proposal_count_by_review_tier": dict(sorted(review_tier_counts.items())),
        "matched_proposal_count": sum(1 for proposal in proposals if proposal.status in {"matched", "exact"}),
        "corrected_proposal_count": sum(
            1
            for proposal in proposals
            if proposal.status in {"corrected", "orthographic_variant", "sequence_safe", "contextual_guess"}
        ),
        "safe_training_proposal_count": len(safe),
        "review_only_proposal_count": len(review_only),
        "reviewable_proposal_count": len(reviewable),
        "unresolved_proposal_count": len(unresolved),
        "min_confidence": min_confidence,
        "sanitizer_mode": sanitizer_mode,
        "dominant_shabad_id": dominant_shabad_id,
        "dominant_shabad_source": dominant_shabad_source,
        "shabad_vote_counts": shabad_vote_counts,
        "top_training_safe": [
            proposal.to_dict()
            for proposal in sorted(safe, key=lambda item: -item.confidence)[:10]
        ],
        "top_review_only": [
            proposal.to_dict()
            for proposal in sorted(review_only, key=lambda item: -item.confidence)[:10]
        ],
        "top_matches": [
            proposal.to_dict()
            for proposal in sorted(reviewable, key=lambda item: -item.confidence)[:10]
        ],
    }


def _summary_markdown(summary: dict[str, Any]) -> str:
    lines = [
        f"# YouTube Caption-Teacher Summary: {summary['video_id']}",
        "",
        f"- Title: {summary['title']}",
        f"- URL: {summary['url']}",
        f"- Recording ID: `{summary['recording_id']}`",
        f"- Inferred shabad: `{summary.get('dominant_shabad_id', '') or 'unknown'}`",
        f"- Caption tokens: {summary['caption_token_count']}",
        f"- Duplicate caption tokens removed: {summary.get('duplicate_caption_token_count', 0)}",
        f"- Training-safe proposals: {summary.get('safe_training_proposal_count', 0)}",
        f"- Review-only proposals: {summary.get('review_only_proposal_count', 0)}",
        f"- Unresolved proposals: {summary['unresolved_proposal_count']}",
        f"- Audio: `{summary['audio_path']}`",
        "",
        "## Top Training-Safe Tokens",
        "",
    ]
    top_matches = summary.get("top_training_safe", [])
    if not top_matches:
        lines.append("No training-safe canonical matches met the confidence threshold.")
    for match in top_matches:
        raw = " ".join(match.get("raw_caption_words", []))
        canonical = " ".join(match.get("canonical_words", []))
        lines.append(
            "- "
            f"{match['confidence']:.4f} {match.get('status', '')} "
            f"`{match['candidate_line_id']}` "
            f"words {match['word_start_index']}:{match['word_end_index']} "
            f"raw `{raw}` -> canonical `{canonical}`"
        )
    review_only = summary.get("top_review_only", [])
    if review_only:
        lines.extend(["", "## Top Review-Only Tokens", ""])
        for match in review_only:
            raw = " ".join(match.get("raw_caption_words", []))
            canonical = " ".join(match.get("canonical_words", []))
            lines.append(
                "- "
                f"{match['confidence']:.4f} {match.get('status', '')} "
                f"`{match['candidate_line_id']}` "
                f"words {match['word_start_index']}:{match['word_end_index']} "
                f"raw `{raw}` -> canonical `{canonical}`"
            )
    lines.append("")
    return "\n".join(lines)


def _register_teacher_recording(
    *,
    output_dir: Path,
    audio_path: Path,
    manifest_path: Path,
    recording_id: str,
    url: str,
    video_id: str,
    title: str,
    caption_languages: Sequence[str],
    dominant_shabad_id: str,
    source_context: dict[str, Any] | None = None,
) -> None:
    manifest_path.parent.mkdir(parents=True, exist_ok=True)
    artifact_dir = os.path.relpath(output_dir, manifest_path.parent)
    notes = {
        "source_type": SOURCE_TYPE,
        "url": url,
        "video_id": video_id,
        "title": title,
        "caption_languages": list(caption_languages),
        "dominant_shabad_id": dominant_shabad_id,
        "inferred_shabad_id": dominant_shabad_id,
        "caption_teacher_dir": artifact_dir,
        "caption_tokens_path": os.path.join(artifact_dir, "caption_tokens.jsonl"),
        "canonical_alignment_proposals_path": os.path.join(
            artifact_dir,
            "canonical_alignment_proposals.jsonl",
        ),
        "summary_path": os.path.join(artifact_dir, "summary.json"),
    }
    if source_context:
        notes["source_context"] = source_context
        for key in (
            "source_collection",
            "content_kind",
            "source_decision",
            "source_reasons",
            "upload_date",
            "was_live",
            "source_channel_handle",
        ):
            if key in source_context:
                notes[key] = source_context[key]
    register_recording(
        audio_path=audio_path,
        manifest_path=manifest_path,
        recording_id=recording_id,
        shabad_id=dominant_shabad_id,
        kind="kirtan",
        split="review",
        has_vocals=True,
        source=SOURCE_TYPE,
        notes=json.dumps(notes, ensure_ascii=False, separators=(",", ":")),
    )


def _slug(value: str) -> str:
    return re.sub(r"[^a-zA-Z0-9]+", "_", value).strip("_").lower() or "video"
