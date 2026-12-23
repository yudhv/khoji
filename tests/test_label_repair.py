from __future__ import annotations

import unittest

from khoji.label_repair import PhraseIndex, context_shabad, repair_window, word_key


def canonical(line_id, shabad_id, text):
    return {"line_id": line_id, "shabad_id": shabad_id, "line_order": 1, "gurmukhi": text}


class LabelRepairTests(unittest.TestCase):
    def setUp(self):
        self.first = "ਜਾ ਤੂ ਮੇਰੈ ਵਲਿ ਹੈ ਤਾ ਕਿਆ ਮੁਹਛੰਦਾ"
        self.second = "ਸਭੁ ਕਿਛੁ ਤੁਧੁ ਵਸਿ ਤੂ ਮੇਰਾ ਸਾਹਿਬੁ"
        self.rows = [canonical("SGGS:A", "SGGS:S", self.first),
                     canonical("SGGS:B", "SGGS:S", self.second)]
        self.packet = {"window_id": "v:0-30", "video_id": "v", "start_seconds": 0,
                       "end_seconds": 30, "clip_path": "clip.mp3", "audio_sha256": "hash",
                       "legacy_decision": "goldish_canonical", "current_proposals": [],
                       "prior_sanitized_gurmukhi": ""}

    def run_repair(self, caption, teacher=None, rows=None, **changes):
        tokens = [{"token_id": f"t:{i}", "token_index": i, "token_text": w,
                   "normalized_text": w, "start_ms": i * 1000, "end_ms": (i + 1) * 1000}
                  for i, w in enumerate(caption.split())]
        row = {"audio_judged": True, "model_ok": True, "model_has_intelligible_voice": True,
               "model_heard_gurmukhi_words": caption if teacher is None else teacher, **changes}
        return repair_window(self.packet, row, tokens, PhraseIndex(rows or self.rows))

    def test_final_short_vowels_only_are_relaxed(self):
        self.assertEqual(word_key("ਵਲਿ"), word_key("ਵਲ"))
        self.assertNotEqual(word_key("ਕਰੇ"), word_key("ਕਰ"))
        self.assertNotEqual(word_key("ਭਰ"), word_key("ਬਰ"))

    def test_corrects_identity_without_completing_unheard_line(self):
        self.packet["current_proposals"] = [{"candidate_line_id": "SGGS:WRONG",
                                              "token_start_ms": 0, "token_end_ms": 10000}]
        row = self.run_repair("ਜਾ ਤੂ ਮੇਰੈ ਵਲ ਹੈ")
        segment = row["segments"][0]
        self.assertEqual(segment["candidate_line_ids"], ["SGGS:A"])
        self.assertEqual(segment["candidates"][0]["supported_phrase"], "ਜਾ ਤੂ ਮੇਰੈ ਵਲਿ ਹੈ")
        self.assertTrue(segment["assignment_changed"])
        self.assertFalse(segment["eligible_for_training"])
        self.assertFalse(segment["eligible_for_gold_eval"])

    def test_two_lines_are_not_collapsed_to_one_window_label(self):
        row = self.run_repair(f"{self.first} {self.second}")
        self.assertEqual([s["candidate_line_ids"] for s in row["segments"]], [["SGGS:A"], ["SGGS:B"]])

    def test_repeated_performed_phrase_is_preserved(self):
        row = self.run_repair("ਜਾ ਤੂ ਮੇਰੈ ਜਾ ਤੂ ਮੇਰੈ")
        self.assertEqual(len(row["segments"]), 2)
        self.assertEqual(row["segments"][1]["start_ms"], 3000)

    def test_teacher_disagreement_does_not_inherit_old_goldish_label(self):
        row = self.run_repair(self.first, teacher=self.second)
        self.assertEqual(row["status"], "quarantined")
        self.assertEqual(row["segments"], [])

    def test_missing_and_no_voice_teacher_cannot_propose_training_labels(self):
        for changes in ({"audio_judged": False}, {"model_ok": False},
                        {"model_has_intelligible_voice": False}):
            row = self.run_repair(self.first, **changes)
            self.assertEqual(row["status"], "quarantined")
            self.assertEqual(row["segments"], [])

    def test_shared_phrase_in_different_lines_remains_ambiguous(self):
        rows = self.rows + [canonical("SGGS:C", "SGGS:T", "ਜਾ ਤੂ ਮੇਰੈ ਮਨ ਹਰਿ ਨਾਮ")]
        segment = self.run_repair("ਜਾ ਤੂ ਮੇਰੈ", rows=rows)["segments"][0]
        self.assertEqual(segment["status"], "ambiguous_line")
        self.assertEqual(segment["candidate_line_ids"], ["SGGS:A", "SGGS:C"])

    def test_identical_lines_keep_all_positive_ids(self):
        rows = self.rows + [canonical("SGGS:C", "SGGS:T", self.first)]
        segment = self.run_repair(self.first, rows=rows)["segments"][0]
        self.assertEqual(segment["status"], "text_equivalent_ids")
        self.assertEqual(len(segment["candidate_line_ids"]), 2)

    def test_other_source_is_diagnostic_not_mapped_into_sggs(self):
        rows = self.rows + [canonical("OTHER:C", "OTHER:T", "ਅਜੂਨੀ ਅਭੰਗ ਅਨਾਥੇ ਅਨੰਗੇ")]
        segment = self.run_repair("ਅਜੂਨੀ ਅਭੰਗ ਅਨਾਥੇ ਅਨੰਗੇ", rows=rows)["segments"][0]
        self.assertEqual(segment["status"], "outside_sggs")

    def test_source_collision_remains_ambiguous(self):
        rows = self.rows + [canonical("OTHER:C", "OTHER:T", self.first)]
        segment = self.run_repair(self.first, rows=rows)["segments"][0]
        self.assertEqual(segment["status"], "ambiguous_source")

    def test_repeated_single_word_is_not_distinctive_evidence(self):
        rows = [canonical("SGGS:C", "SGGS:T", "ਹਰਿ ਹਰਿ ਹਰਿ ਹਰਿ")]
        self.assertEqual(self.run_repair("ਹਰਿ ਹਰਿ ਹਰਿ", rows=rows)["segments"], [])

    def test_no_phrase_spans_outside_audio_window(self):
        self.packet["start_seconds"] = 1
        self.assertEqual(self.run_repair("ਜਾ ਤੂ ਮੇਰੈ")["segments"], [])

    def test_context_requires_two_windows_and_abstains_at_transition(self):
        index = PhraseIndex(self.rows + [canonical("SGGS:C", "SGGS:T", "ਅਜੂਨੀ ਅਭੰਗ ਅਨਾਥੇ")])
        def neighbor(name, text):
            return {"window_id": name, "model_ok": True, "model_has_intelligible_voice": True,
                    "raw_caption_words": text, "model_heard_gurmukhi_words": text}
        first = neighbor("a", self.first)
        self.assertIsNone(context_shabad([first, first], index))
        self.assertEqual(context_shabad([first, neighbor("b", self.second)], index), "SGGS:S")
        self.assertIsNone(context_shabad([first, neighbor("b", self.second),
                                          neighbor("c", "ਅਜੂਨੀ ਅਭੰਗ ਅਨਾਥੇ")], index))

    def test_joined_words_keep_source_tokens_and_canonical_word_ranges(self):
        canonical_text = "ਜਪਿ ਮਨ ਸਤਿ ਨਾਮੁ ਸਦਾ ਸਤਿ ਨਾਮੁ"
        joined = "ਜਪ ਮਨ ਸਤਿਨਾਮ ਸਦਾ ਸਤਿਨਾਮ"
        rows = [canonical("SGGS:REFRAIN", "SGGS:S", canonical_text)]
        for caption, teacher in [(joined, joined), (joined, canonical_text), (canonical_text, joined)]:
            with self.subTest(caption=caption, teacher=teacher):
                segment = self.run_repair(caption, teacher, rows)["segments"][0]
                self.assertEqual(segment["candidates"][0]["word_ranges"], [[0, 7]])
                self.assertEqual(segment["caption_token_ids"], [f"t:{i}" for i in range(len(caption.split()))])
                self.assertEqual(segment["end_ms"], len(caption.split()) * 1000)
                self.assertEqual(segment["teacher_word_ranges"], [[0, len(teacher.split())]])
                self.assertEqual(segment["candidates"][0]["supported_phrase"], canonical_text)
                self.assertFalse(segment["eligible_for_training"])

    def test_split_source_word_matches_joined_canonical_word(self):
        rows = [canonical("SGGS:C", "SGGS:S", "ਇਛਾ ਪੂਰਕੁ ਸਰਬ ਸੁਖਦਾਤਾ ਹਰਿ")]
        segment = self.run_repair("ਇਛਾ ਪੂਰਕ ਸਰਬ ਸੁਖ ਦਾਤਾ ਹਰਿ", "ਇਛਾ ਪੂਰਕ ਸਰਬ ਸੁਖਦਾਤਾ ਹਰਿ", rows)["segments"][0]
        self.assertEqual(segment["candidates"][0]["word_ranges"], [[0, 5]])
        self.assertEqual(len(segment["caption_token_ids"]), 6)

    def test_spacing_does_not_relax_internal_vowels_or_aspiration(self):
        rows = [canonical("SGGS:C", "SGGS:S", "ਜਪਿ ਮਨ ਸਤਿ ਨਾਮੁ")]
        for text in ["ਜਪ ਮਨ ਸਤੀਨਾਮ", "ਜਪ ਮਨ ਸਤਿਨੋਮ", "ਜਪ ਮਨ ਸਤਿਭਾਮ"]:
            self.assertEqual(self.run_repair(text, rows=rows)["segments"], [])

    def test_joined_repeats_and_spacing_ambiguity_are_preserved(self):
        rows = [canonical("SGGS:C", "SGGS:S", "ਜਪਿ ਮਨ ਸਤਿ ਨਾਮੁ"),
                canonical("OTHER:D", "OTHER:T", "ਜਪਿ ਮਨ ਸਤਿਨਾਮੁ")]
        result = self.run_repair("ਜਪ ਮਨ ਸਤਿਨਾਮ ਜਪ ਮਨ ਸਤਿਨਾਮ", rows=rows)
        self.assertEqual(len(result["segments"]), 2)
        for segment in result["segments"]:
            self.assertEqual(segment["status"], "ambiguous_source")
            self.assertEqual(segment["candidate_line_ids"], ["OTHER:D", "SGGS:C"])
        self.assertEqual(result["segments"][1]["start_ms"], 3000)

    def test_spacing_cannot_complete_unheard_canonical_word_or_cross_lines(self):
        rows = [canonical("SGGS:C", "SGGS:S", "ਜਪਿ ਮਨ ਸਤਿਨਾਮੁ"),
                canonical("SGGS:D", "SGGS:S", "ਸਦਾ ਸਤਿ ਨਾਮੁ")]
        self.assertEqual(self.run_repair("ਜਪ ਮਨ ਸਤਿ", rows=rows)["segments"], [])
        self.assertEqual(self.run_repair("ਮਨ ਸਤਿਨਾਮ ਸਦਾ", rows=rows)["segments"], [])


if __name__ == "__main__":
    unittest.main()
