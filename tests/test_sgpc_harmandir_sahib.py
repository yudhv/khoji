from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from subprocess import CompletedProcess
from unittest.mock import patch

from khoji.sgpc_harmandir_sahib import (
    DEFAULT_CHANNEL_URL,
    SOURCE_COLLECTION,
    candidate_from_video_info,
    classify_sgpc_video,
    discover_channel_urls,
    queued_sgpc_urls,
    read_source_manifest,
    write_source_manifest,
)


class SgpcHarmandirSahibTests(unittest.TestCase):
    def test_discovers_only_video_entries_from_streams_tab(self) -> None:
        payload = """
        {
          "entries": [
            {"id": "HEYF1SBNEb8", "webpage_url": "https://www.youtube.com/watch?v=HEYF1SBNEb8"},
            {"id": "", "webpage_url": "https://www.youtube.com/@SGPCSriAmritsar/videos"},
            {"id": "HEYF1SBNEb8", "url": "HEYF1SBNEb8"}
          ]
        }
        """
        with patch(
            "khoji.sgpc_harmandir_sahib._run_command",
            return_value=CompletedProcess([], 0, stdout=payload, stderr=""),
        ):
            urls = discover_channel_urls(limit=3)

        self.assertTrue(DEFAULT_CHANNEL_URL.endswith("/streams"))
        self.assertEqual(
            urls,
            ["https://www.youtube.com/watch?v=HEYF1SBNEb8"],
        )

    def test_accepts_sgpc_harmandir_sahib_kirtan_with_punjabi_captions(self) -> None:
        candidate = candidate_from_video_info(
            "https://www.youtube.com/live/GRyVEm0ZChs",
            {
                "id": "GRyVEm0ZChs",
                "title": (
                    "Official SGPC LIVE | Gurbani Kirtan | "
                    "Sachkhand Sri Harmandir Sahib, Sri Amritsar | 20.06.2026"
                ),
                "webpage_url": "https://www.youtube.com/watch?v=GRyVEm0ZChs",
                "uploader_id": "@SGPCSriAmritsar",
                "channel": "SGPC, Sri Amritsar",
                "duration": 7606,
                "duration_string": "2:06:46",
                "upload_date": "20260620",
                "was_live": True,
                "automatic_captions": {
                    "pa": [{"ext": "json3"}, {"ext": "vtt"}],
                    "en": [{"ext": "vtt"}],
                },
            },
        )

        self.assertTrue(candidate.accepted)
        self.assertEqual(candidate.content_kind, "kirtan")
        self.assertEqual(candidate.caption_formats["pa"], ("json3", "vtt"))
        self.assertIn("sgpc_harmandir_kirtan_with_punjabi_captions", candidate.reasons)
        self.assertEqual(candidate.source_context()["source_collection"], SOURCE_COLLECTION)

    def test_rejects_katha_even_when_punjabi_captions_exist(self) -> None:
        decision, content_kind, reasons = classify_sgpc_video(
            title=(
                "Hukamnama Katha (discourse) Gurdwara Sri Manji Sahib Diwan Hall, "
                "Sri Amritsar | Saturday 20.06.2026"
            ),
            uploader_id="@SGPCSriAmritsar",
            channel="SGPC, Sri Amritsar",
            caption_languages=("pa",),
        )

        self.assertEqual(decision, "reject")
        self.assertEqual(content_kind, "katha")
        self.assertIn("katha_or_discourse_title", reasons)

    def test_missing_punjabi_captions_is_not_ingested_by_default(self) -> None:
        decision, content_kind, reasons = classify_sgpc_video(
            title="Official SGPC LIVE | Gurbani Kirtan | Sachkhand Sri Harmandir Sahib",
            uploader_id="@SGPCSriAmritsar",
            channel="SGPC, Sri Amritsar",
            caption_languages=("en",),
        )

        self.assertEqual(decision, "review")
        self.assertEqual(content_kind, "unknown")
        self.assertIn("missing_punjabi_auto_captions", reasons)

    def test_queue_and_source_manifest_round_trip(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            queue = root / "urls.txt"
            queue.write_text(
                "\n".join(
                    [
                        "# comment",
                        "https://www.youtube.com/live/GRyVEm0ZChs",
                        "https://www.youtube.com/live/GRyVEm0ZChs",
                        "https://www.youtube.com/live/ewWGjtYVdBU",
                    ]
                ),
                encoding="utf-8",
            )

            urls = queued_sgpc_urls(
                url_file=queue,
                extra_urls=["https://www.youtube.com/live/4lXmx8P5r-Y"],
            )
            self.assertEqual(
                urls,
                [
                    "https://www.youtube.com/live/4lXmx8P5r-Y",
                    "https://www.youtube.com/live/GRyVEm0ZChs",
                    "https://www.youtube.com/live/ewWGjtYVdBU",
                ],
            )

            candidate = candidate_from_video_info(
                urls[0],
                {
                    "id": "4lXmx8P5r-Y",
                    "title": "Official SGPC LIVE | Gurbani Kirtan | Sachkhand Sri Harmandir Sahib",
                    "uploader_id": "@SGPCSriAmritsar",
                    "channel": "SGPC, Sri Amritsar",
                    "automatic_captions": {"pa-orig": [{"ext": "json3"}]},
                },
            )
            manifest = root / "source_manifest.jsonl"
            write_source_manifest([candidate], manifest)
            [restored] = read_source_manifest(manifest)

        self.assertEqual(restored.video_id, "4lXmx8P5r-Y")
        self.assertEqual(restored.caption_languages, ("pa-orig",))
        self.assertEqual(restored.caption_formats["pa-orig"], ("json3",))
        self.assertEqual(restored.decision, "accept")


if __name__ == "__main__":
    unittest.main()
