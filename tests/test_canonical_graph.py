from __future__ import annotations

import io
import json
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path

from khoji.canonical_graph import CanonicalGurmukhiIndex
from khoji.cli import main
from khoji.gurmukhi_units import (
    compile_gurmukhi_unit_records,
    write_gurmukhi_unit_records,
)
from khoji.models import Line, Shabad


class CanonicalGurmukhiIndexTests(unittest.TestCase):
    def test_exact_unicode_line_lookup_retrieves_canonical_line(self) -> None:
        index = CanonicalGurmukhiIndex(_unit_records())

        matches = index.lookup_line("ਕਾਹੇ ਰੇ ਬਨ ਖੋਜਨ ਜਾਈ ॥")

        self.assertEqual(len(matches), 1)
        self.assertEqual(matches[0].shabad_id, "SGGS:DSB")
        self.assertEqual(matches[0].line_id, "SGGS:Q7PD")

    def test_rejects_english_transliteration_query(self) -> None:
        index = CanonicalGurmukhiIndex(_unit_records())

        with self.assertRaisesRegex(ValueError, "Unicode Gurmukhi"):
            index.lookup_phrase("kahe re ban")

    def test_phrase_lookup_returns_containing_line_and_word_range(self) -> None:
        index = CanonicalGurmukhiIndex(_unit_records())

        matches = index.lookup_phrase("ਬਨ ਖੋਜਨ")

        self.assertEqual(len(matches), 1)
        self.assertEqual(matches[0].line_id, "SGGS:Q7PD")
        self.assertEqual(matches[0].word_range.start, 2)
        self.assertEqual(matches[0].word_range.end, 4)
        self.assertEqual(matches[0].phrase, "ਬਨ ਖੋਜਨ")

    def test_word_range_lookup_inside_line(self) -> None:
        index = CanonicalGurmukhiIndex(_unit_records())

        match = index.word_range("SGGS:Q7PD", 1, 3)

        self.assertEqual(match.phrase, "ਰੇ ਬਨ")
        self.assertEqual(match.word_range.start, 1)
        self.assertEqual(match.word_range.end, 3)

    def test_unit_id_lookup_returns_unit_range(self) -> None:
        records = _unit_records()
        index = CanonicalGurmukhiIndex(records)
        first_line = next(record for record in records if record.line_id == "SGGS:Q7PD")

        matches = index.lookup_unit_ids(first_line.unit_ids[:2])

        self.assertTrue(any(match.line_id == "SGGS:Q7PD" for match in matches))
        first_match = next(match for match in matches if match.line_id == "SGGS:Q7PD")
        self.assertEqual(first_match.unit_start, 0)
        self.assertEqual(first_match.unit_end, 2)
        self.assertEqual(first_match.units, ["ਕਾ", "ਹੇ"])

    def test_cli_lookup_canonical_outputs_json_matches(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            output_path = Path(directory) / "units.jsonl"
            write_gurmukhi_unit_records(_unit_records(), output_path)
            stdout = io.StringIO()

            with redirect_stdout(stdout):
                exit_code = main(
                    [
                        "lookup-canonical",
                        "--units",
                        str(output_path),
                        "--phrase",
                        "ਕਾਹੇ ਰੇ ਬਨ",
                        "--json",
                    ]
                )

            self.assertEqual(exit_code, 0)
            payload = json.loads(stdout.getvalue())
            self.assertEqual(payload[0]["line_id"], "SGGS:Q7PD")
            self.assertEqual(payload[0]["word_range"], {"start": 0, "end": 3})


class CanonicalShabadGraphTests(unittest.TestCase):
    def test_known_label_sequence_is_representable(self) -> None:
        graph = CanonicalGurmukhiIndex(_unit_records()).graph_for_shabad("SGGS:DSB")

        result = graph.validate_path(
            [
                graph.line_start("SGGS:Q7PD"),
                graph.line_continue("SGGS:Q7PD"),
                graph.line_end("SGGS:Q7PD"),
                graph.line_start("SGGS:RAHAO"),
                graph.line_end("SGGS:RAHAO"),
            ]
        )

        self.assertTrue(result.valid)
        self.assertEqual(
            [transition.reason for transition in result.transitions],
            ["same_line", "same_line", "next_line", "same_line"],
        )

    def test_impossible_line_jump_is_rejected(self) -> None:
        graph = CanonicalGurmukhiIndex(_unit_records()).graph_for_shabad("SGGS:DSB")

        result = graph.validate_path(
            [
                graph.line_start("SGGS:Q7PD"),
                graph.line_start("SGGS:LAST"),
            ]
        )

        self.assertFalse(result.valid)
        self.assertEqual(result.invalid_index, 1)
        self.assertEqual(result.transitions[0].reason, "impossible_line_jump")

    def test_repeat_phrase_reuses_canonical_line_text(self) -> None:
        graph = CanonicalGurmukhiIndex(_unit_records()).graph_for_shabad("SGGS:DSB")
        repeat_state = graph.repeat_phrase("SGGS:Q7PD", 2, 4)

        transition = graph.transition(
            graph.line_continue("SGGS:Q7PD"),
            repeat_state,
        )

        self.assertTrue(transition.allowed)
        self.assertEqual(transition.reason, "repeat_current_phrase")
        self.assertEqual(repeat_state.word_range.start, 2)
        self.assertEqual(
            graph.by_line_id[repeat_state.line_id].word_units[2:4],
            ["ਬਨ", "ਖੋਜਨ"],
        )

    def test_rahao_return_and_limited_backward_phrase_repeat(self) -> None:
        graph = CanonicalGurmukhiIndex(_unit_records()).graph_for_shabad("SGGS:DSB")

        rahao = graph.transition(
            graph.line_continue("SGGS:LAST"),
            graph.rahao_return("SGGS:RAHAO"),
        )
        nearby_repeat = graph.transition(
            graph.line_continue("SGGS:LAST"),
            graph.repeat_phrase("SGGS:THIRD", 0, 2),
        )
        distant_repeat = graph.transition(
            graph.line_continue("SGGS:LAST"),
            graph.repeat_phrase("SGGS:Q7PD", 0, 2),
        )

        self.assertTrue(rahao.allowed)
        self.assertEqual(rahao.reason, "rahao_return")
        self.assertTrue(nearby_repeat.allowed)
        self.assertEqual(nearby_repeat.reason, "limited_backward_phrase_repeat")
        self.assertFalse(distant_repeat.allowed)
        self.assertEqual(distant_repeat.reason, "phrase_repeat_outside_window")

    def test_non_lexical_and_silence_can_return_to_previous_line_or_wait(self) -> None:
        graph = CanonicalGurmukhiIndex(_unit_records()).graph_for_shabad("SGGS:DSB")

        result = graph.validate_path(
            [
                graph.line_continue("SGGS:RAHAO"),
                graph.non_lexical("SGGS:RAHAO"),
                graph.line_continue("SGGS:RAHAO"),
                graph.silence("SGGS:RAHAO"),
                graph.wait(),
                graph.wait(),
            ]
        )

        self.assertTrue(result.valid)
        self.assertEqual(result.transitions[-1].reason, "wait_holds")


def _unit_records():
    return compile_gurmukhi_unit_records([_kahe_re_ban_shabad()])


def _kahe_re_ban_shabad() -> Shabad:
    return Shabad(
        shabad_id="SGGS:DSB",
        title="Kahe Re Ban",
        lines=(
            Line(
                shabad_id="SGGS:DSB",
                line_id="SGGS:Q7PD",
                order=1,
                gurmukhi="ਕਾਹੇ ਰੇ ਬਨ ਖੋਜਨ ਜਾਈ ॥",
            ),
            Line(
                shabad_id="SGGS:DSB",
                line_id="SGGS:RAHAO",
                order=2,
                gurmukhi="ਸਰਬ ਨਿਵਾਸੀ ਸਦਾ ਅਲੇਪਾ ਤੋਹੀ ਸੰਗਿ ਸਮਾਈ ॥੧॥ ਰਹਾਉ ॥",
                section="Rahao",
                is_refrain=True,
            ),
            Line(
                shabad_id="SGGS:DSB",
                line_id="SGGS:THIRD",
                order=3,
                gurmukhi="ਪੁਹਪ ਮਧਿ ਜਿਉ ਬਾਸੁ ਬਸਤੁ ਹੈ ਮੁਕਰ ਮਾਹਿ ਜੈਸੇ ਛਾਈ ॥",
            ),
            Line(
                shabad_id="SGGS:DSB",
                line_id="SGGS:LAST",
                order=4,
                gurmukhi="ਤੈਸੇ ਹੀ ਹਰਿ ਬਸੇ ਨਿਰੰਤਰਿ ਘਟ ਹੀ ਖੋਜਹੁ ਭਾਈ ॥੧॥",
            ),
        ),
    )


if __name__ == "__main__":
    unittest.main()
