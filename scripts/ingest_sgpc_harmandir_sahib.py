from __future__ import annotations

import argparse
import json
from pathlib import Path

from khoji.sgpc_harmandir_sahib import (
    DEFAULT_CHANNEL_URL,
    DEFAULT_SOURCE_MANIFEST,
    DEFAULT_URL_FILE,
    SOURCE_COLLECTION,
    SgpcVideoCandidate,
    discover_channel_urls,
    inspect_sgpc_url,
    queued_sgpc_urls,
    write_source_manifest,
)
from khoji.youtube_caption_teacher import (
    DEFAULT_AUDIO_FORMAT,
    DEFAULT_AUDIO_QUALITY,
    DEFAULT_AUDIO_SOURCE_FORMAT,
    DEFAULT_CAPTION_LANGUAGES,
    DEFAULT_GURMUKHI_UNITS,
    DEFAULT_MIN_CONFIDENCE,
    DEFAULT_OUTPUT_ROOT,
    DEFAULT_RECORDING_MANIFEST,
    ingest_youtube_caption_teacher,
)


def main() -> int:
    parser = argparse.ArgumentParser(
        description=(
            "Discover/filter SGPC Sri Amritsar Harmandir Sahib kirtan replays, "
            "then optionally ingest accepted videos through the YouTube "
            "caption-teacher pipeline."
        )
    )
    parser.add_argument("--url", action="append", default=[], help="YouTube URL to scan or ingest")
    parser.add_argument("--url-file", type=Path, default=DEFAULT_URL_FILE)
    parser.add_argument("--channel-url", default=DEFAULT_CHANNEL_URL)
    parser.add_argument(
        "--discover-limit",
        type=int,
        default=0,
        help="Discover this many recent channel entries with yt-dlp before reading the URL queue.",
    )
    parser.add_argument("--source-manifest", type=Path, default=DEFAULT_SOURCE_MANIFEST)
    parser.add_argument("--units", type=Path, default=DEFAULT_GURMUKHI_UNITS)
    parser.add_argument("--output-root", type=Path, default=DEFAULT_OUTPUT_ROOT)
    parser.add_argument("--recordings", type=Path, default=DEFAULT_RECORDING_MANIFEST)
    parser.add_argument("--yt-dlp-command", default="yt-dlp")
    parser.add_argument("--caption-language", action="append", dest="caption_languages")
    parser.add_argument("--audio-format", default=DEFAULT_AUDIO_FORMAT)
    parser.add_argument(
        "--audio-quality",
        default=DEFAULT_AUDIO_QUALITY,
        help="yt-dlp/ffmpeg VBR quality for converted audio; 5 is compact and suitable for ASR.",
    )
    parser.add_argument(
        "--audio-source-format",
        default=DEFAULT_AUDIO_SOURCE_FORMAT,
        help="yt-dlp input format selector; use 139 for compact native AAC on SGPC replays.",
    )
    parser.add_argument("--min-confidence", type=float, default=DEFAULT_MIN_CONFIDENCE)
    parser.add_argument("--force", action="store_true")
    parser.add_argument("--metadata-only", action="store_true")
    parser.add_argument(
        "--skip-download",
        action="store_true",
        help="Reuse existing audio/caption files and only re-run parsing/sanitization.",
    )
    parser.add_argument("--no-register", action="store_true")
    parser.add_argument(
        "--include-review",
        action="store_true",
        help="Also ingest videos classified as review instead of only accepted kirtan videos.",
    )
    parser.add_argument(
        "--limit",
        type=int,
        default=0,
        help="Maximum accepted/review videos to ingest after filtering. 0 means no limit.",
    )
    parser.add_argument("--json", action="store_true", help="Print machine-readable JSON lines")
    args = parser.parse_args()

    urls = []
    if args.discover_limit:
        urls.extend(
            discover_channel_urls(
                channel_url=args.channel_url,
                limit=args.discover_limit,
                yt_dlp_command=args.yt_dlp_command,
            )
        )
    urls.extend(
        queued_sgpc_urls(
            url_file=args.url_file,
            extra_urls=args.url,
        )
    )
    urls = list(dict.fromkeys(urls))
    if not urls:
        raise SystemExit(f"No URLs provided and no queued URLs found in {args.url_file}")

    candidates = [
        inspect_sgpc_url(url, yt_dlp_command=args.yt_dlp_command)
        for url in urls
    ]
    write_source_manifest(candidates, args.source_manifest)

    selected = [
        candidate
        for candidate in candidates
        if _should_ingest(candidate, include_review=args.include_review)
    ]
    if args.limit > 0:
        selected = selected[: args.limit]

    if args.metadata_only:
        for candidate in candidates:
            _print_candidate(candidate, json_output=args.json)
        if not args.json:
            print(f"Wrote SGPC source manifest to {args.source_manifest}")
        return 0

    caption_languages = tuple(args.caption_languages or DEFAULT_CAPTION_LANGUAGES)
    for candidate in selected:
        result = ingest_youtube_caption_teacher(
            url=candidate.url,
            units_path=args.units,
            output_root=args.output_root,
            recording_manifest_path=args.recordings,
            yt_dlp_command=args.yt_dlp_command,
            caption_languages=caption_languages,
            audio_format=args.audio_format,
            audio_quality=args.audio_quality,
            audio_source_format=args.audio_source_format,
            min_confidence=args.min_confidence,
            force=args.force,
            download=not args.skip_download,
            register=not args.no_register,
            source_context=candidate.source_context(),
        )
        payload = {
            "source_collection": SOURCE_COLLECTION,
            "video_id": result.video_id,
            "recording_id": result.recording_id,
            "decision": candidate.decision,
            "content_kind": candidate.content_kind,
            "caption_tokens": result.caption_token_count,
            "training_safe_proposals": result.safe_training_proposal_count,
            "review_only_proposals": result.review_only_proposal_count,
            "unresolved_proposals": result.unresolved_proposal_count,
            "output_dir": str(result.output_dir),
        }
        if args.json:
            print(json.dumps(payload, ensure_ascii=False, separators=(",", ":")))
        else:
            print(
                "Ingested SGPC "
                f"{result.video_id}: recording_id={result.recording_id}, "
                f"tokens={result.caption_token_count}, "
                f"training_safe={result.safe_training_proposal_count}, "
                f"review_only={result.review_only_proposal_count}, "
                f"unresolved={result.unresolved_proposal_count}, "
                f"output={result.output_dir}"
            )

    skipped_count = len(candidates) - len(selected)
    if not args.json:
        print(
            f"SGPC scan complete: {len(selected)} selected, "
            f"{skipped_count} skipped/rejected, manifest={args.source_manifest}"
        )
    return 0


def _should_ingest(candidate: SgpcVideoCandidate, *, include_review: bool) -> bool:
    if candidate.decision == "accept":
        return True
    return include_review and candidate.decision == "review"


def _print_candidate(candidate: SgpcVideoCandidate, *, json_output: bool) -> None:
    if json_output:
        print(json.dumps(candidate.to_dict(), ensure_ascii=False, separators=(",", ":")))
        return
    print(
        f"{candidate.video_id} {candidate.decision}/{candidate.content_kind}: "
        f"{candidate.title} ({', '.join(candidate.reasons)})"
    )


if __name__ == "__main__":
    raise SystemExit(main())
