from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from khoji.gurmukhi_units import compile_gurmukhi_unit_records
from khoji.models import Line, Shabad
from khoji.youtube_caption_teacher import (
    _dominant_vote_is_decisive,
    _dominant_shabad_from_existing_summary,
    _infer_dominant_shabad_from_caption_tokens,
    dedupe_caption_tokens,
    parse_json3_caption_tokens,
    parse_youtube_video_id,
    proposal_is_training_safe,
    read_url_queue,
    sanitize_caption_text,
    sanitize_caption_tokens,
    sanitize_caption_tokens_by_local_shabad_windows,
)


class YoutubeCaptionTeacherTests(unittest.TestCase):
    def test_dominant_vote_accepts_duplicate_canonical_leaders(self) -> None:
        self.assertTrue(
            _dominant_vote_is_decisive(
                {"SGGS:919": 11_713, "SGGS:A47": 11_713, "SGGS:GZC": 4_204}
            )
        )
        self.assertFalse(
            _dominant_vote_is_decisive(
                {"SGGS:S1": 11_713, "SGGS:S2": 11_200, "SGGS:S3": 10_900}
            )
        )

    def test_reads_queue_and_parses_video_ids(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            queue = Path(directory) / "urls.txt"
            queue.write_text(
                "\n".join(
                    [
                        "# comment",
                        "https://www.youtube.com/watch?v=AkmxRoC3R20",
                        "https://youtu.be/zqp-GMgkxgI",
                        "https://www.youtube.com/watch?v=AkmxRoC3R20",
                    ]
                ),
                encoding="utf-8",
            )

            self.assertEqual(
                read_url_queue(queue),
                [
                    "https://www.youtube.com/watch?v=AkmxRoC3R20",
                    "https://youtu.be/zqp-GMgkxgI",
                ],
            )
            self.assertEqual(
                parse_youtube_video_id("https://www.youtube.com/watch?v=AkmxRoC3R20"),
                "AkmxRoC3R20",
            )
            self.assertEqual(parse_youtube_video_id("https://youtu.be/zqp-GMgkxgI"), "zqp-GMgkxgI")

    def test_parses_json3_caption_tokens_with_offsets(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            caption_path = Path(directory) / "captions.pa.json3"
            caption_path.write_text(
                json.dumps(
                    {
                        "events": [
                            {
                                "tStartMs": 1000,
                                "dDurationMs": 1000,
                                "segs": [
                                    {"utf8": ">> ਕਾਹੇ ", "tOffsetMs": 0},
                                    {"utf8": "ਰੇ ਬਨ", "tOffsetMs": 500},
                                    {"utf8": "\n"},
                                ],
                            }
                        ]
                    },
                    ensure_ascii=False,
                ),
                encoding="utf-8",
            )

            tokens = parse_json3_caption_tokens(
                caption_path,
                video_id="vid",
                language="pa",
            )

            self.assertEqual([token.token_text for token in tokens], ["ਕਾਹੇ", "ਰੇ", "ਬਨ"])
            self.assertEqual([token.normalized_text for token in tokens], ["ਕਾਹੇ", "ਰੇ", "ਬਨ"])
            self.assertEqual((tokens[0].start_ms, tokens[0].end_ms), (1000, 1500))
            self.assertEqual((tokens[-1].start_ms, tokens[-1].end_ms), (1750, 2000))
            self.assertEqual(sanitize_caption_text(">> <unk> ਕਾਹੇ"), "ਕਾਹੇ")
            self.assertEqual(sanitize_caption_text("[ਗੀਤ ਗਾਉਣਾ] ਕਾਹੇ"), "ਕਾਹੇ")

    def test_sanitizes_caption_words_to_one_token_canonical_corrections(self) -> None:
        records = compile_gurmukhi_unit_records([_fixture_shabad()])
        tokens = [
            _token("vid:pa:000000", "vid", 0, "ਕਾਹੇ", 1000, 1100),
            _token("vid:pa:000001", "vid", 1, "ਰੇ", 1100, 1200),
            _token("vid:pa:000002", "vid", 2, "ਬਨ", 1200, 1300),
            _token("vid:pa:000003", "vid", 3, "ਖੋਜਲ", 1300, 1400),
            _token("vid:pa:000004", "vid", 4, "ਜਾਈ", 1400, 1500),
            _token("vid:pa:000005", "vid", 5, "ਧੁੰਦਲਾ", 1500, 1600),
        ]

        proposals = sanitize_caption_tokens(
            tokens,
            records,
            min_confidence=0.66,
        )

        self.assertEqual(len(proposals), len(tokens))
        self.assertEqual([proposal.raw_caption_words for proposal in proposals[:5]], [
            ("ਕਾਹੇ",),
            ("ਰੇ",),
            ("ਬਨ",),
            ("ਖੋਜਲ",),
            ("ਜਾਈ",),
        ])
        self.assertEqual([proposal.canonical_words for proposal in proposals[:5]], [
            ("ਕਾਹੇ",),
            ("ਰੇ",),
            ("ਬਨ",),
            ("ਖੋਜਨ",),
            ("ਜਾਈ",),
        ])
        self.assertEqual([proposal.status for proposal in proposals[:5]], [
            "exact",
            "exact",
            "exact",
            "orthographic_variant",
            "exact",
        ])
        self.assertTrue(all(proposal_is_training_safe(proposal) for proposal in proposals[:5]))
        self.assertEqual(proposals[3].word_start_index, 3)
        self.assertEqual(proposals[3].word_end_index, 4)
        self.assertEqual(proposals[4].word_start_index, 4)
        self.assertEqual(proposals[4].word_end_index, 5)
        self.assertTrue(
            any(
                proposal.status == "unresolved"
                and proposal.raw_caption_words == ("ਧੁੰਦਲਾ",)
                for proposal in proposals
            )
        )

    def test_exact_corpus_word_anchors_instead_of_being_overcorrected(self) -> None:
        records = compile_gurmukhi_unit_records([_fixture_shabad()])
        tokens = [
            _token("vid:pa:000000", "vid", 0, "ਕਾਹੇ", 1000, 1100),
            _token("vid:pa:000001", "vid", 1, "ਰੇ", 1100, 1200),
            _token("vid:pa:000002", "vid", 2, "ਬਨ", 1200, 1300),
            _token("vid:pa:000003", "vid", 3, "ਜਾਈ", 1300, 1400),
        ]

        proposals = sanitize_caption_tokens(
            tokens,
            records,
            min_confidence=0.66,
        )

        self.assertEqual(proposals[3].status, "exact")
        self.assertEqual(proposals[3].raw_caption_words, ("ਜਾਈ",))
        self.assertEqual(proposals[3].canonical_words, ("ਜਾਈ",))
        self.assertEqual(proposals[3].word_start_index, 4)
        self.assertEqual(proposals[3].alignment_reason, "exact_word_anchor")

    def test_dedupes_identical_caption_tracks(self) -> None:
        tokens = [
            _token("vid:pa-orig:000000", "vid", 0, "ਕਾਹੇ", 1000, 1100, language="pa-orig"),
            _token("vid:pa:000001", "vid", 1, "ਕਾਹੇ", 1000, 1100, language="pa"),
            _token("vid:pa:000002", "vid", 2, "ਰੇ", 1100, 1200, language="pa"),
        ]

        unique, duplicate_count = dedupe_caption_tokens(tokens)

        self.assertEqual(duplicate_count, 1)
        self.assertEqual([token.token_text for token in unique], ["ਕਾਹੇ", "ਰੇ"])
        self.assertEqual(unique[0].language, "pa-orig")

    def test_reuses_existing_dominant_shabad_summary(self) -> None:
        records = compile_gurmukhi_unit_records([_fixture_shabad()])
        with tempfile.TemporaryDirectory() as directory:
            summary_path = Path(directory) / "summary.json"
            summary_path.write_text(
                json.dumps(
                    {
                        "dominant_shabad_id": "SGGS:S1",
                        "caption_token_count": 12,
                    },
                    ensure_ascii=False,
                ),
                encoding="utf-8",
            )

            shabad_id, counts = _dominant_shabad_from_existing_summary(
                Path(directory),
                records,
            )

        self.assertEqual(shabad_id, "SGGS:S1")
        self.assertEqual(counts, {"SGGS:S1": 12})

    def test_fast_dominant_shabad_vote_uses_adjacent_caption_phrases(self) -> None:
        records = compile_gurmukhi_unit_records(_ambiguous_phrase_fixture_shabads())
        tokens = [
            _token("vid:pa:000000", "vid", 0, "ਕਾਹੇ", 1000, 1100),
            _token("vid:pa:000001", "vid", 1, "ਰੇ", 1100, 1200),
            _token("vid:pa:000002", "vid", 2, "ਬਨ", 1200, 1300),
        ]

        shabad_id, counts = _infer_dominant_shabad_from_caption_tokens(tokens, records)

        self.assertEqual(shabad_id, "SGGS:S1")
        self.assertGreater(counts["SGGS:S1"], counts["SGGS:S2"])

    def test_dominant_vote_handles_sung_and_canonical_gurbani_endings(self) -> None:
        records = compile_gurmukhi_unit_records(_speech_variant_vote_fixture_shabads())
        words = "ਮੂਰਤ ਪੰਚ ਪ੍ਰਮਾਣ ਪੁਰਖ ਗੁਰ ਅਰਜਨ ਪਿਖੋ ਨੈਣ ਗੁਰ ਅਰਜਨ ਪਿਖੋ ਨੈਣ".split()
        tokens = [
            _token(f"vid:pa:{index:06d}", "vid", index, word, index * 100, index * 100 + 90)
            for index, word in enumerate(words)
        ]

        shabad_id, counts = _infer_dominant_shabad_from_caption_tokens(tokens, records)

        self.assertEqual(shabad_id, "SGGS:TARGET")
        self.assertGreater(counts["SGGS:TARGET"], counts["VAARANBHAIGU:DISTRACTOR"])

    def test_selected_shabad_aligns_sung_and_canonical_gurbani_endings(self) -> None:
        records = compile_gurmukhi_unit_records([_speech_variant_vote_fixture_shabads()[0]])
        words = "ਮੂਰਤ ਪੰਚ ਪ੍ਰਮਾਣ ਪੁਰਖ ਗੁਰ ਅਰਜਨ ਪਿਖੋ ਨੈਣ".split()
        tokens = [
            _token(f"vid:pa:{index:06d}", "vid", index, word, index * 100, index * 100 + 90)
            for index, word in enumerate(words)
        ]

        proposals = sanitize_caption_tokens(tokens, records)

        self.assertEqual(
            [proposal.canonical_words for proposal in proposals],
            [("ਮੂਰਤਿ",), ("ਪੰਚ",), ("ਪ੍ਰਮਾਣ",), ("ਪੁਰਖੁ",), ("ਗੁਰੁ",), ("ਅਰਜੁਨੁ",), ("ਪਿਖਹੁ",), ("ਨਯਣ",)],
        )

    def test_local_window_sanitizer_switches_shabads_in_long_recording(self) -> None:
        records = compile_gurmukhi_unit_records(_ambiguous_phrase_fixture_shabads())
        tokens = [
            _token("vid:pa:000000", "vid", 0, "ਕਾਹੇ", 1000, 1100),
            _token("vid:pa:000001", "vid", 1, "ਰੇ", 1100, 1200),
            _token("vid:pa:000002", "vid", 2, "ਬਨ", 1200, 1300),
            _token("vid:pa:000003", "vid", 3, "ਖੋਜਨ", 1300, 1400),
            _token("vid:pa:000004", "vid", 4, "ਜਾਈ", 1400, 1500),
            _token("vid:pa:000005", "vid", 5, "ਕਾਹੇ", 1_900_000, 1_900_100),
            _token("vid:pa:000006", "vid", 6, "ਮਨ", 1_900_100, 1_900_200),
            _token("vid:pa:000007", "vid", 7, "ਰੇ", 1_900_200, 1_900_300),
            _token("vid:pa:000008", "vid", 8, "ਹਰਿ", 1_900_300, 1_900_400),
            _token("vid:pa:000009", "vid", 9, "ਬਨ", 1_900_400, 1_900_500),
            _token("vid:pa:000010", "vid", 10, "ਧਿਆਈ", 1_900_500, 1_900_600),
        ]

        proposals = sanitize_caption_tokens_by_local_shabad_windows(
            tokens,
            records,
            window_ms=60_000,
        )

        self.assertEqual({proposal.candidate_shabad_id for proposal in proposals[:5]}, {"SGGS:S1"})
        self.assertEqual({proposal.candidate_shabad_id for proposal in proposals[5:]}, {"SGGS:S2"})

    def test_local_window_sanitizer_splits_mixed_shabads_inside_large_window(self) -> None:
        records = compile_gurmukhi_unit_records(_ambiguous_phrase_fixture_shabads())
        tokens = [
            _token("vid:pa:000000", "vid", 0, "ਕਾਹੇ", 1000, 1100),
            _token("vid:pa:000001", "vid", 1, "ਰੇ", 1100, 1200),
            _token("vid:pa:000002", "vid", 2, "ਬਨ", 1200, 1300),
            _token("vid:pa:000003", "vid", 3, "ਖੋਜਨ", 1300, 1400),
            _token("vid:pa:000004", "vid", 4, "ਜਾਈ", 1400, 1500),
            _token("vid:pa:000005", "vid", 5, "ਕਾਹੇ", 90_000, 90_100),
            _token("vid:pa:000006", "vid", 6, "ਮਨ", 90_100, 90_200),
            _token("vid:pa:000007", "vid", 7, "ਰੇ", 90_200, 90_300),
            _token("vid:pa:000008", "vid", 8, "ਹਰਿ", 90_300, 90_400),
            _token("vid:pa:000009", "vid", 9, "ਬਨ", 90_400, 90_500),
            _token("vid:pa:000010", "vid", 10, "ਧਿਆਈ", 90_500, 90_600),
        ]

        proposals = sanitize_caption_tokens_by_local_shabad_windows(
            tokens,
            records,
            window_ms=180_000,
        )

        self.assertEqual({proposal.candidate_shabad_id for proposal in proposals[:5]}, {"SGGS:S1"})
        self.assertEqual({proposal.candidate_shabad_id for proposal in proposals[5:]}, {"SGGS:S2"})

    def test_local_window_sanitizer_splits_transition_inside_thirty_seconds(self) -> None:
        records = compile_gurmukhi_unit_records(_ambiguous_phrase_fixture_shabads())
        first_words = "ਕਾਹੇ ਰੇ ਬਨ ਖੋਜਨ ਜਾਈ".split()
        second_words = "ਕਾਹੇ ਮਨ ਰੇ ਹਰਿ ਬਨ ਧਿਆਈ".split()
        tokens = [
            _token(f"vid:pa:{index:06d}", "vid", index, word, 1000 + index * 100, 1090 + index * 100)
            for index, word in enumerate(first_words)
        ]
        tokens.extend(
            _token(
                f"vid:pa:{index + len(first_words):06d}",
                "vid",
                index + len(first_words),
                word,
                20_000 + index * 100,
                20_090 + index * 100,
            )
            for index, word in enumerate(second_words)
        )

        proposals = sanitize_caption_tokens_by_local_shabad_windows(
            tokens,
            records,
            window_ms=30_000,
        )

        self.assertEqual(
            {proposal.candidate_shabad_id for proposal in proposals[: len(first_words)]},
            {"SGGS:S1"},
        )
        self.assertEqual(
            {proposal.candidate_shabad_id for proposal in proposals[len(first_words) :]},
            {"SGGS:S2"},
        )

    def test_points_noisy_repeated_caption_tokens_inside_one_shabad(self) -> None:
        records = compile_gurmukhi_unit_records([_repeated_fixture_shabad()])
        tokens = [
            _token("vid:pa:000000", "vid", 0, "ਫਿਰ", 1000, 1100),
            _token("vid:pa:000001", "vid", 1, "ਸੰਕਟ", 1100, 1200),
            _token("vid:pa:000002", "vid", 2, "ਜੋਨ", 1200, 1300),
            _token("vid:pa:000003", "vid", 3, "ਦਰਬ", 1300, 1400),
            _token("vid:pa:000004", "vid", 4, "ਜਪਿਓ", 1400, 1500),
            _token("vid:pa:000005", "vid", 5, "ਜਿਨ", 1500, 1600),
            _token("vid:pa:000006", "vid", 6, "ਅਰਜਨ", 1600, 1700),
            _token("vid:pa:000007", "vid", 7, "ਜਨ", 1700, 1800),
            _token("vid:pa:000008", "vid", 8, "ਦੇਵ", 1800, 1900),
            _token("vid:pa:000009", "vid", 9, "ਗੁਰੂ", 1900, 2000),
            _token("vid:pa:000010", "vid", 10, "ਨਹਿਓ", 2000, 2100),
        ]

        proposals = sanitize_caption_tokens(
            tokens,
            records,
            min_confidence=0.66,
        )

        by_raw = {proposal.raw_caption_words[0]: proposal for proposal in proposals}
        self.assertEqual(by_raw["ਦਰਬ"].canonical_words, ("ਗਰਭ",))
        self.assertEqual(by_raw["ਦਰਬ"].word_start_index, 8)
        self.assertEqual(by_raw["ਜਪਿਓ"].canonical_words, ("ਜਪੵਉ",))
        self.assertEqual(by_raw["ਜਿਨ"].canonical_words, ("ਜਿਨੑ",))
        self.assertEqual(by_raw["ਅਰਜਨ"].canonical_words, ("ਅਰਜੁਨ",))
        self.assertEqual(by_raw["ਜਨ"].status, "unresolved")
        self.assertEqual(by_raw["ਜਨ"].canonical_words, ())
        self.assertEqual(by_raw["ਨਹਿਓ"].canonical_words, ("ਨ", "ਆਯਉ"))
        self.assertEqual(by_raw["ਨਹਿਓ"].word_start_index, 9)
        self.assertEqual(by_raw["ਨਹਿਓ"].word_end_index, 11)

    def test_time_locality_prefers_fast_next_span_over_older_lookalike(self) -> None:
        records = compile_gurmukhi_unit_records([_banayo_lookalike_fixture_shabad()])
        tokens = [
            _token("vid:pa:000000", "vid", 0, "ਗਰਭ", 1000, 1100),
            _token("vid:pa:000001", "vid", 1, "ਨਾਇਓ", 1150, 1250),
        ]

        proposals = sanitize_caption_tokens(
            tokens,
            records,
            min_confidence=0.66,
        )

        self.assertEqual(proposals[1].canonical_words, ("ਨ", "ਆਯਉ"))
        self.assertEqual(proposals[1].candidate_line_id, "SGGS:C")
        self.assertEqual(proposals[1].word_start_index, 4)
        self.assertEqual(proposals[1].word_end_index, 6)

    def test_time_locality_allows_far_match_after_pause(self) -> None:
        records = compile_gurmukhi_unit_records([_banayo_lookalike_fixture_shabad()])
        tokens = [
            _token("vid:pa:000000", "vid", 0, "ਗਰਭ", 1000, 1100),
            _token("vid:pa:000001", "vid", 1, "ਬਨਾਇਓ", 8000, 8100),
        ]

        proposals = sanitize_caption_tokens(
            tokens,
            records,
            min_confidence=0.66,
        )

        self.assertEqual(proposals[1].canonical_words, ("ਬਨਾਇਓ",))
        self.assertEqual(proposals[1].candidate_line_id, "SGGS:P")

    def test_time_gap_accepts_noisy_bhramte_firte_line_span(self) -> None:
        records = compile_gurmukhi_unit_records([_bhramte_fixture_shabad()])
        tokens = [
            _token("vid:pa:000000", "vid", 0, "ਜਬ", 125360, 125920),
            _token("vid:pa:000001", "vid", 1, "ਲਉ", 125920, 126479),
            _token("vid:pa:000002", "vid", 2, "ਨਹੀ", 126479, 127200),
            _token("vid:pa:000003", "vid", 3, "ਭਾਗ", 127200, 132959),
            _token("vid:pa:000004", "vid", 4, "ਲਾਰ", 129520, 130160),
            _token("vid:pa:000005", "vid", 5, "ਉਦੈ", 130720, 136560),
            _token("vid:pa:000006", "vid", 6, "ਸਭੁ", 132959, 134160),
            _token("vid:pa:000007", "vid", 7, "ਪ੍ਰਭ", 134160, 140319),
            _token("vid:pa:000008", "vid", 8, "ਬਿਨਤੀ", 136560, 137920),
            _token("vid:pa:000009", "vid", 9, "ਬਹੁਤਾਇਓ", 137920, 142000),
        ]

        proposals = sanitize_caption_tokens(
            tokens,
            records,
            min_confidence=0.66,
        )

        by_raw = {proposal.raw_caption_words[0]: proposal for proposal in proposals}
        self.assertEqual(by_raw["ਸਭੁ"].canonical_words, ("ਤਬ",))
        self.assertEqual(by_raw["ਪ੍ਰਭ"].canonical_words, ("ਲਉ", "ਭ੍ਰਮਤੇ"))
        self.assertEqual(by_raw["ਪ੍ਰਭ"].word_start_index, 7)
        self.assertEqual(by_raw["ਪ੍ਰਭ"].word_end_index, 9)
        self.assertEqual(by_raw["ਬਿਨਤੀ"].canonical_words, ("ਫਿਰਤੇ",))
        self.assertEqual(by_raw["ਬਿਨਤੀ"].word_start_index, 9)
        self.assertEqual(by_raw["ਬਿਨਤੀ"].word_end_index, 10)
        self.assertEqual(by_raw["ਬਹੁਤਾਇਓ"].canonical_words, ("ਬਹੁ", "ਧਾਯਉ"))
        self.assertEqual(by_raw["ਬਹੁਤਾਇਓ"].word_start_index, 10)
        self.assertEqual(by_raw["ਬਹੁਤਾਇਓ"].word_end_index, 12)

    def test_repeat_restart_accepts_second_bhramte_phrase(self) -> None:
        records = compile_gurmukhi_unit_records([_bhramte_fixture_shabad()])
        tokens = [
            _token("vid:pa:000000", "vid", 0, "ਉਦੈ", 130720, 136560),
            _token("vid:pa:000001", "vid", 1, "ਸਭੁ", 132959, 134160),
            _token("vid:pa:000002", "vid", 2, "ਪ੍ਰਭ", 134160, 140319),
            _token("vid:pa:000003", "vid", 3, "ਬਿਨਤੀ", 136560, 137920),
            _token("vid:pa:000004", "vid", 4, "ਬਹੁਤਾਇਓ", 137920, 142000),
            _token("vid:pa:000005", "vid", 5, "ਸਭ", 140319, 143840),
            _token("vid:pa:000006", "vid", 6, "ਤੇ", 142000, 148200),
            _token("vid:pa:000007", "vid", 7, "ਬਿਨਤੀ", 143840, 145200),
            _token("vid:pa:000008", "vid", 8, "ਬਹੁਤਾਇਓ", 145200, 148200),
        ]

        proposals = sanitize_caption_tokens(
            tokens,
            records,
            min_confidence=0.66,
        )

        self.assertEqual(proposals[5].canonical_words, ("ਤਬ",))
        self.assertEqual(proposals[5].word_start_index, 6)
        self.assertEqual(proposals[5].word_end_index, 7)
        self.assertEqual(proposals[6].status, "unresolved")
        self.assertEqual(proposals[6].canonical_words, ())
        self.assertEqual(proposals[7].status, "unresolved")
        self.assertEqual(proposals[7].canonical_words, ())
        self.assertEqual(proposals[8].canonical_words, ("ਬਹੁ", "ਧਾਯਉ"))
        self.assertEqual(proposals[8].word_start_index, 10)
        self.assertEqual(proposals[8].word_end_index, 12)
        self.assertFalse(proposal_is_training_safe(proposals[8]))

    def test_noisy_dev_guru_sankat_phrase_bridges_dropped_words(self) -> None:
        records = compile_gurmukhi_unit_records([_repeated_fixture_shabad()])
        tokens = [
            _token("vid:pa:000000", "vid", 0, "ਜਿਨ", 199200, 199920),
            _token("vid:pa:000001", "vid", 1, "ਅਰਜਨ", 199920, 205319),
            _token("vid:pa:000002", "vid", 2, "ਤੇ", 202319, 205319),
            _token("vid:pa:000003", "vid", 3, "ਸੰਤ", 205760, 206879),
            _token("vid:pa:000004", "vid", 4, "ਜੋ", 206879, 211680),
            _token("vid:pa:000005", "vid", 5, "ਕਰਿ", 208720, 209120),
            _token("vid:pa:000006", "vid", 6, "ਅਪਨਾਇਓ", 209120, 213360),
        ]

        proposals = sanitize_caption_tokens(
            tokens,
            records,
            min_confidence=0.66,
        )

        self.assertEqual(proposals[2].canonical_words, ("ਦੇਵ",))
        self.assertEqual(proposals[2].word_start_index, 3)
        self.assertEqual(proposals[2].word_end_index, 4)
        self.assertEqual(proposals[3].canonical_words, ("ਗੁਰੂ", "ਫਿਰਿ", "ਸੰਕਟ"))
        self.assertEqual(proposals[3].word_start_index, 4)
        self.assertEqual(proposals[3].word_end_index, 7)
        self.assertEqual(proposals[4].canonical_words, ("ਜੋਨਿ",))
        self.assertEqual(proposals[4].word_start_index, 7)
        self.assertEqual(proposals[5].canonical_words, ("ਗਰਭ",))
        self.assertEqual(proposals[5].word_start_index, 8)
        self.assertEqual(proposals[6].status, "unresolved")
        self.assertEqual(proposals[6].canonical_words, ())


def _token(
    token_id: str,
    video_id: str,
    token_index: int,
    text: str,
    start_ms: int,
    end_ms: int,
    *,
    language: str = "pa",
):
    from khoji.youtube_caption_teacher import CaptionToken

    return CaptionToken(
        token_id=token_id,
        video_id=video_id,
        language=language,
        token_text=text,
        normalized_text=text,
        start_ms=start_ms,
        end_ms=end_ms,
        event_index=0,
        segment_index=token_index,
        token_index=token_index,
        event_text=text,
    )


def _fixture_shabad() -> Shabad:
    return Shabad(
        shabad_id="SGGS:S1",
        title="Fixture",
        lines=(
            Line(
                shabad_id="SGGS:S1",
                line_id="SGGS:L1",
                order=1,
                gurmukhi="ਕਾਹੇ ਰੇ ਬਨ ਖੋਜਨ ਜਾਈ ॥",
            ),
            Line(
                shabad_id="SGGS:S1",
                line_id="SGGS:L2",
                order=2,
                gurmukhi="ਸਰਬ ਨਿਵਾਸੀ ਸਦਾ ਅਲੇਪਾ ॥",
            ),
        ),
    )


def _ambiguous_phrase_fixture_shabads() -> list[Shabad]:
    return [
        Shabad(
            shabad_id="SGGS:S1",
            title="Phrase Target",
            lines=(
                Line(
                    shabad_id="SGGS:S1",
                    line_id="SGGS:S1L1",
                    order=1,
                    gurmukhi="ਕਾਹੇ ਰੇ ਬਨ ਖੋਜਨ ਜਾਈ ॥",
                ),
            ),
        ),
        Shabad(
            shabad_id="SGGS:S2",
            title="Ambiguous Word Target",
            lines=(
                Line(
                    shabad_id="SGGS:S2",
                    line_id="SGGS:S2L1",
                    order=1,
                    gurmukhi="ਕਾਹੇ ਮਨ ਰੇ ਹਰਿ ਬਨ ਧਿਆਈ ॥",
                ),
            ),
        ),
    ]


def _repeated_fixture_shabad() -> Shabad:
    return Shabad(
        shabad_id="SGGS:VMD",
        title="Repeated Fixture",
        lines=(
            Line(
                shabad_id="SGGS:VMD",
                line_id="SGGS:ZQ32",
                order=1,
                gurmukhi="ਜਪੵਉ ਜਿਨੑ ਅਰਜੁਨ ਦੇਵ ਗੁਰੂ ਫਿਰਿ ਸੰਕਟ ਜੋਨਿ ਗਰਭ ਨ ਆਯਉ ॥",
            ),
        ),
    )


def _speech_variant_vote_fixture_shabads() -> list[Shabad]:
    return [
        Shabad(
            shabad_id="SGGS:TARGET",
            title="Canonical Target",
            lines=(
                Line(
                    shabad_id="SGGS:TARGET",
                    line_id="SGGS:TARGET-L1",
                    order=1,
                    gurmukhi="ਮੂਰਤਿ ਪੰਚ ਪ੍ਰਮਾਣ ਪੁਰਖੁ ਗੁਰੁ ਅਰਜੁਨੁ ਪਿਖਹੁ ਨਯਣ ॥",
                ),
            ),
        ),
        Shabad(
            shabad_id="VAARANBHAIGU:DISTRACTOR",
            title="Generic Distractor",
            lines=(
                Line(
                    shabad_id="VAARANBHAIGU:DISTRACTOR",
                    line_id="VAARANBHAIGU:DISTRACTOR-L1",
                    order=1,
                    gurmukhi="ਗੁਰ ਅਰਜਨ ਕਰਿ ਸੇਉ ਢੋਇਆ ॥",
                ),
            ),
        ),
    ]


def _banayo_lookalike_fixture_shabad() -> Shabad:
    return Shabad(
        shabad_id="SGGS:VMD",
        title="Banayo Lookalike Fixture",
        lines=(
            Line(
                shabad_id="SGGS:VMD",
                line_id="SGGS:P",
                order=1,
                gurmukhi="ਪਿਛਲੀ ਪੰਕਤੀ ਵਿਚਿ ਕਿਛੁ ਬਨਾਇਓ ॥",
            ),
            Line(
                shabad_id="SGGS:VMD",
                line_id="SGGS:C",
                order=2,
                gurmukhi="ਫਿਰਿ ਸੰਕਟ ਜੋਨਿ ਗਰਭ ਨ ਆਯਉ ॥",
            ),
        ),
    )


def _bhramte_fixture_shabad() -> Shabad:
    return Shabad(
        shabad_id="SGGS:VMD",
        title="Bhramte Fixture",
        lines=(
            Line(
                shabad_id="SGGS:VMD",
                line_id="SGGS:8JNF",
                order=1,
                gurmukhi="ਜਬ ਲਉ ਨਹੀ ਭਾਗ ਲਿਲਾਰ ਉਦੈ ਤਬ ਲਉ ਭ੍ਰਮਤੇ ਫਿਰਤੇ ਬਹੁ ਧਾਯਉ ॥",
            ),
        ),
    )


if __name__ == "__main__":
    unittest.main()
