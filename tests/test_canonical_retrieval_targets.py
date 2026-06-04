from __future__ import annotations

import unittest
from collections import defaultdict

from khoji.canonical_retrieval_targets import (
    HARD_NEGATIVE_CATEGORIES,
    HARD_NEGATIVE_NEARBY,
    HARD_NEGATIVE_RAHAO_REFRAIN,
    HARD_NEGATIVE_RANDOM,
    HARD_NEGATIVE_SAME_SHABAD,
    HARD_NEGATIVE_UNIT_OVERLAP_SIMILAR,
    CanonicalRetrievalTargetError,
    build_canonical_retrieval_target_table,
)
from khoji.gurmukhi_units import compile_gurmukhi_unit_records
from khoji.models import Line, Shabad


class CanonicalRetrievalTargetTableTests(unittest.TestCase):
    def test_builds_line_targets_from_canonical_unit_records(self) -> None:
        table = build_canonical_retrieval_target_table(
            _unit_records(),
            nearby_line_window=1,
            phrase_window_sizes=(2,),
        )

        target = table.line_target("SGGS:A2")

        self.assertEqual(target.target_id, "SGGS:A2")
        self.assertEqual(target.shabad_id, "SGGS:A")
        self.assertEqual(target.line_order, 2)
        self.assertEqual(target.gurmukhi, "ਸਰਬ ਨਿਵਾਸੀ ਸਦਾ ਅਲੇਪਾ ਰਹਾਉ ॥")
        self.assertEqual(target.normalized_gurmukhi, "ਸਰਬ ਨਿਵਾਸੀ ਸਦਾ ਅਲੇਪਾ ਰਹਾਉ")
        self.assertEqual(
            target.word_units,
            ("ਸਰਬ", "ਨਿਵਾਸੀ", "ਸਦਾ", "ਅਲੇਪਾ", "ਰਹਾਉ"),
        )
        self.assertEqual(len(target.unit_ids), len(target.akhar_units))
        self.assertEqual(target.previous_line_id, "SGGS:A1")
        self.assertEqual(target.next_line_id, "SGGS:A3")
        self.assertEqual(target.nearby_line_ids, ("SGGS:A1", "SGGS:A3"))
        self.assertTrue(target.is_refrain)
        self.assertTrue(target.is_rahao_section)
        self.assertEqual(target.refrain_line_ids, ("SGGS:A2",))
        self.assertGreater(len(target.phrase_target_ids), 0)

    def test_model_feature_payloads_exclude_source_transliteration_and_english(self) -> None:
        table = build_canonical_retrieval_target_table(
            _unit_records(),
            phrase_window_sizes=(2,),
        )

        line_payload = table.line_target("SGGS:A1").to_model_features()
        phrase_payload = table.phrase_targets_for_line("SGGS:A1")[0].to_model_features()

        for payload in (line_payload, phrase_payload):
            self.assertNotIn("source_gurmukhi", payload)
            self.assertNotIn("source_gurmukhi_encoding", payload)
            self.assertNotIn("transliteration", payload)
            self.assertNotIn("english", payload)
            self.assertNotIn("section", payload)

    def test_builds_word_window_phrase_targets(self) -> None:
        table = build_canonical_retrieval_target_table(
            _unit_records(),
            phrase_window_sizes=(2, 3),
        )

        line_target = table.line_target("SGGS:A1")
        phrases = table.phrase_targets_for_line("SGGS:A1")
        first_phrase = phrases[0]

        self.assertEqual(first_phrase.target_id, "SGGS:A1:w0-2")
        self.assertEqual(first_phrase.word_start, 0)
        self.assertEqual(first_phrase.word_end, 2)
        self.assertEqual(first_phrase.normalized_gurmukhi, "ਕਾਹੇ ਰੇ")
        self.assertEqual(first_phrase.word_units, ("ਕਾਹੇ", "ਰੇ"))
        self.assertEqual(first_phrase.akhar_units, line_target.akhar_units[:3])
        self.assertEqual(first_phrase.unit_ids, line_target.unit_ids[:3])
        self.assertIn(first_phrase.target_id, line_target.phrase_target_ids)

    def test_generates_all_hard_negative_categories(self) -> None:
        table = build_canonical_retrieval_target_table(_unit_records())

        negatives = table.hard_negatives(
            "SGGS:A1",
            per_category_limit=3,
            random_limit=2,
            random_seed=17,
        )

        by_category = _by_category(negatives)
        self.assertEqual(set(by_category), set(HARD_NEGATIVE_CATEGORIES))
        self.assertEqual(
            [candidate.line_id for candidate in by_category[HARD_NEGATIVE_SAME_SHABAD]],
            ["SGGS:A2", "SGGS:A3", "SGGS:A4"],
        )
        self.assertEqual(
            [candidate.line_id for candidate in by_category[HARD_NEGATIVE_NEARBY]],
            ["SGGS:A2"],
        )
        self.assertEqual(
            [candidate.line_id for candidate in by_category[HARD_NEGATIVE_RAHAO_REFRAIN]],
            ["SGGS:A2", "SGGS:B2"],
        )
        similar_ids = [
            candidate.line_id
            for candidate in by_category[HARD_NEGATIVE_UNIT_OVERLAP_SIMILAR]
        ]
        self.assertIn("SGGS:B1", similar_ids)
        self.assertEqual(len(by_category[HARD_NEGATIVE_RANDOM]), 2)
        self.assertTrue(all(candidate.line_id != "SGGS:A1" for candidate in negatives))

    def test_excludes_requested_lines_from_hard_negatives(self) -> None:
        table = build_canonical_retrieval_target_table(_unit_records())

        negatives = table.hard_negatives(
            "SGGS:A1",
            per_category_limit=5,
            random_limit=5,
            random_seed=3,
            exclude_line_ids={"SGGS:A2"},
        )

        self.assertNotIn("SGGS:A1", {candidate.line_id for candidate in negatives})
        self.assertNotIn("SGGS:A2", {candidate.line_id for candidate in negatives})

    def test_unknown_line_raises(self) -> None:
        table = build_canonical_retrieval_target_table(_unit_records())

        with self.assertRaisesRegex(CanonicalRetrievalTargetError, "Unknown line_id"):
            table.hard_negatives("SGGS:MISSING")


def _by_category(candidates):
    by_category = defaultdict(list)
    for candidate in candidates:
        by_category[candidate.category].append(candidate)
    return by_category


def _unit_records():
    return compile_gurmukhi_unit_records([_primary_shabad(), _secondary_shabad()])


def _primary_shabad() -> Shabad:
    return Shabad(
        shabad_id="SGGS:A",
        title="Primary fixture",
        lines=(
            Line(
                shabad_id="SGGS:A",
                line_id="SGGS:A1",
                order=1,
                gurmukhi="ਕਾਹੇ ਰੇ ਬਨ ਖੋਜਨ ਜਾਈ ॥",
                transliteration="kahe re ban khojan jai",
                english="Fixture English should not enter targets.",
            ),
            Line(
                shabad_id="SGGS:A",
                line_id="SGGS:A2",
                order=2,
                gurmukhi="ਸਰਬ ਨਿਵਾਸੀ ਸਦਾ ਅਲੇਪਾ ਰਹਾਉ ॥",
                section="Rahao",
                is_refrain=True,
            ),
            Line(
                shabad_id="SGGS:A",
                line_id="SGGS:A3",
                order=3,
                gurmukhi="ਬਨ ਖੋਜਨ ਹਰਿ ਨਾਮੁ ਗਾਵਹੁ ॥",
            ),
            Line(
                shabad_id="SGGS:A",
                line_id="SGGS:A4",
                order=4,
                gurmukhi="ਹਰਿ ਨਾਮੁ ਜਪਹੁ ਮਨ ਮੇਰੇ ॥",
            ),
        ),
    )


def _secondary_shabad() -> Shabad:
    return Shabad(
        shabad_id="SGGS:B",
        title="Secondary fixture",
        lines=(
            Line(
                shabad_id="SGGS:B",
                line_id="SGGS:B1",
                order=1,
                gurmukhi="ਕਾਹੇ ਮਨ ਹਰਿ ਚੇਤਿ ॥",
            ),
            Line(
                shabad_id="SGGS:B",
                line_id="SGGS:B2",
                order=2,
                gurmukhi="ਰਾਮ ਨਾਮੁ ਰਹਾਉ ॥",
                section="Rahao",
                is_refrain=True,
            ),
            Line(
                shabad_id="SGGS:B",
                line_id="SGGS:B3",
                order=3,
                gurmukhi="ਦੂਖ ਭੰਜਨ ਤੇਰਾ ਨਾਮੁ ॥",
            ),
        ),
    )


if __name__ == "__main__":
    unittest.main()

