from __future__ import annotations

import argparse
from pathlib import Path

from khoji.youtube_caption_teacher import (
    DEFAULT_AUDIO_FORMAT,
    DEFAULT_AUDIO_QUALITY,
    DEFAULT_AUDIO_SOURCE_FORMAT,
    DEFAULT_CAPTION_LANGUAGES,
    DEFAULT_GURMUKHI_UNITS,
    DEFAULT_MIN_CONFIDENCE,
    DEFAULT_OUTPUT_ROOT,
    DEFAULT_RECORDING_MANIFEST,
    DEFAULT_URL_FILE,
    ingest_youtube_caption_teacher,
    read_url_queue,
)


def main() -> int:
    parser = argparse.ArgumentParser(
        description=(
            "Download YouTube audio and Punjabi json3 captions, then sanitize "
            "caption-token proposals against canonical Gurmukhi units."
        )
    )
    parser.add_argument("--url", action="append", default=[], help="YouTube URL to ingest")
    parser.add_argument("--url-file", type=Path, default=DEFAULT_URL_FILE)
    parser.add_argument("--units", type=Path, default=DEFAULT_GURMUKHI_UNITS)
    parser.add_argument("--output-root", type=Path, default=DEFAULT_OUTPUT_ROOT)
    parser.add_argument("--recordings", type=Path, default=DEFAULT_RECORDING_MANIFEST)
    parser.add_argument("--yt-dlp-command", default="yt-dlp")
    parser.add_argument("--caption-language", action="append", dest="caption_languages")
    parser.add_argument("--audio-format", default=DEFAULT_AUDIO_FORMAT)
    parser.add_argument("--audio-quality", default=DEFAULT_AUDIO_QUALITY)
    parser.add_argument("--audio-source-format", default=DEFAULT_AUDIO_SOURCE_FORMAT)
    parser.add_argument("--min-confidence", type=float, default=DEFAULT_MIN_CONFIDENCE)
    parser.add_argument("--force", action="store_true")
    parser.add_argument(
        "--skip-download",
        action="store_true",
        help="Reuse existing audio/caption files and only re-run parsing/sanitization.",
    )
    parser.add_argument("--no-register", action="store_true")
    args = parser.parse_args()

    urls = args.url or read_url_queue(args.url_file)
    deduped_urls = list(dict.fromkeys(urls))
    if not deduped_urls:
        raise SystemExit(f"No URLs provided and no queued URLs found in {args.url_file}")

    caption_languages = tuple(args.caption_languages or DEFAULT_CAPTION_LANGUAGES)
    for url in deduped_urls:
        result = ingest_youtube_caption_teacher(
            url=url,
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
        )
        print(
            "Ingested "
            f"{result.video_id}: tokens={result.caption_token_count}, "
            f"matched={result.matched_proposal_count}, "
            f"unresolved={result.unresolved_proposal_count}, "
            f"recording_id={result.recording_id}, "
            f"output={result.output_dir}"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
