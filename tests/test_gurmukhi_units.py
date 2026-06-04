from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from khoji.cli import main
from khoji.gurmukhi_units import (
    compile_gurmukhi_unit_records,
    legacy_gurmukhi_to_unicode,
    normalize_model_gurmukhi,
    tokenize_akhar_units,
    tokenize_word_units,
)
from khoji.models import Line, Shabad


class GurmukhiUnitCompilerTests(unittest.TestCase):
    def test_converts_shabados_legacy_line_to_unicode(self) -> None:
        converted = legacy_gurmukhi_to_unicode("kwhy ry; bn Kojn jweI ]")

        self.assertEqual(converted, "ਕਾਹੇ ਰੇ; ਬਨ ਖੋਜਨ ਜਾਈ ॥")
        self.assertEqual(
            normalize_model_gurmukhi(converted),
            "ਕਾਹੇ ਰੇ ਬਨ ਖੋਜਨ ਜਾਈ",
        )

    def test_tokenizes_words_and_initial_akhar_units(self) -> None:
        line = "ਕਾਹੇ ਰੇ ਬਨ ਖੋਜਨ ਜਾਈ ॥"

        self.assertEqual(
            tokenize_word_units(line),
            ["ਕਾਹੇ", "ਰੇ", "ਬਨ", "ਖੋਜਨ", "ਜਾਈ"],
        )
        self.assertEqual(
            tokenize_akhar_units("ਕ੍ਰਾਂਤ"),
            ["ਕ੍ਰਾਂ", "ਤ"],
        )

    def test_compiles_records_without_transliteration_or_translation_fields(self) -> None:
        records = compile_gurmukhi_unit_records([_kahe_re_ban_shabad()])

        self.assertEqual(len(records), 2)
        first = records[0].to_dict()
        self.assertEqual(first["shabad_id"], "SGGS:AAA")
        self.assertEqual(first["line_id"], "SGGS:L001")
        self.assertEqual(first["line_order"], 1)
        self.assertEqual(first["source_gurmukhi"], "kwhy ry; bn Kojn jweI ]")
        self.assertEqual(first["source_gurmukhi_encoding"], "shabados_legacy")
        self.assertEqual(first["gurmukhi"], "ਕਾਹੇ ਰੇ; ਬਨ ਖੋਜਨ ਜਾਈ ॥")
        self.assertEqual(first["normalized_gurmukhi"], "ਕਾਹੇ ਰੇ ਬਨ ਖੋਜਨ ਜਾਈ")
        self.assertEqual(
            first["word_units"],
            ["ਕਾਹੇ", "ਰੇ", "ਬਨ", "ਖੋਜਨ", "ਜਾਈ"],
        )
        self.assertEqual(len(first["unit_ids"]), len(first["akhar_units"]))
        self.assertNotIn("transliteration", first)
        self.assertNotIn("english", first)
        self.assertNotIn("translations", first)

    def test_unit_ids_are_stable_independent_of_line_order(self) -> None:
        shabad = _kahe_re_ban_shabad()
        reversed_shabad = Shabad(
            shabad_id=shabad.shabad_id,
            title=shabad.title,
            lines=tuple(reversed(shabad.lines)),
        )

        by_line = {
            record.line_id: record.unit_ids
            for record in compile_gurmukhi_unit_records([shabad])
        }
        reversed_by_line = {
            record.line_id: record.unit_ids
            for record in compile_gurmukhi_unit_records([reversed_shabad])
        }

        self.assertEqual(by_line, reversed_by_line)

    def test_cli_writes_jsonl_artifact(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            corpus_path = root / "corpus.jsonl"
            output_path = root / "units.jsonl"
            corpus_path.write_text(
                json.dumps(_kahe_re_ban_mapping(), ensure_ascii=False) + "\n",
                encoding="utf-8",
            )

            exit_code = main(
                [
                    "compile-gurmukhi-units",
                    "--corpus",
                    str(corpus_path),
                    "--output",
                    str(output_path),
                ]
            )

            self.assertEqual(exit_code, 0)
            lines = output_path.read_text(encoding="utf-8").splitlines()
            self.assertEqual(len(lines), 1)
            record = json.loads(lines[0])
            self.assertEqual(record["normalized_gurmukhi"], "ਕਾਹੇ ਰੇ ਬਨ ਖੋਜਨ ਜਾਈ")


def _kahe_re_ban_shabad() -> Shabad:
    return Shabad(
        shabad_id="SGGS:AAA",
        title="Kahe Re Ban",
        lines=(
            Line(
                shabad_id="SGGS:AAA",
                line_id="SGGS:L001",
                order=1,
                gurmukhi="kwhy ry; bn Kojn jweI ]",
                transliteration="kahe re ban khojan jai",
                english="Why do you go looking for Him in the forest?",
                metadata={
                    "gurmukhi_encoding": "Shabad OS 4.x database field; not Unicode-normalized",
                    "translations": [
                        {
                            "source": "Fixture",
                            "language": "English",
                            "text": "Why do you go looking?",
                        }
                    ],
                },
            ),
            Line(
                shabad_id="SGGS:AAA",
                line_id="SGGS:L002",
                order=2,
                gurmukhi="srb invwsI sdw Alypw; qohI sMig smweI ]1] rhwau ]",
                section="Rahao",
                is_refrain=True,
                metadata={
                    "gurmukhi_encoding": "Shabad OS 4.x database field; not Unicode-normalized",
                },
            ),
        ),
    )


def _kahe_re_ban_mapping() -> dict:
    return {
        "shabad_id": "SGGS:AAA",
        "title": "Kahe Re Ban",
        "lines": [
            {
                "line_id": "SGGS:L001",
                "order": 1,
                "gurmukhi": "kwhy ry; bn Kojn jweI ]",
                "transliteration": "kahe re ban khojan jai",
                "english": "Why do you go looking for Him in the forest?",
                "metadata": {
                    "gurmukhi_encoding": "Shabad OS 4.x database field; not Unicode-normalized",
                },
            }
        ],
    }


if __name__ == "__main__":
    unittest.main()
