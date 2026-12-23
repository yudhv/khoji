from __future__ import annotations

import importlib.util
from pathlib import Path
import tempfile
import unittest


spec = importlib.util.spec_from_file_location(
    "youtube_pool_audit", Path(__file__).resolve().parents[1] / "scripts/audit_youtube_teacher_pool.py"
)
audit = importlib.util.module_from_spec(spec)
spec.loader.exec_module(audit)


class YoutubeTeacherPoolAuditTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        path = Path(self.directory.name) / "clip.mp3"
        path.touch()
        self.row = {
            "window_id": "v:0-30", "video_id": "v", "start_seconds": 0,
            "end_seconds": 30, "clip_path": str(path), "audio_judged": True,
            "model_ok": True, "model_has_intelligible_voice": True,
            "model_corpus_decisive": True, "model_corpus_shabad_id": "SGGS:S",
            "sanitizer_shabad_id": "SGGS:S", "label_decision": "goldish_canonical",
            "canonical_agreement": {"model_coverage": 1, "source_coverage": 1},
        }
        self.proposal = {"candidate_line_id": "SGGS:L", "review_tier": "training_safe"}

    def evaluate(self, **changes):
        return audit.audit_window({**self.row, **changes}, [self.proposal], {"SGGS:L": {}})

    def test_model_agreement_never_promotes_to_gold_or_training(self):
        result = self.evaluate()
        self.assertEqual(result["reasons"], [])
        self.assertEqual(result["audit_route"], "verify_line_and_timing")
        self.assertFalse(result["eligible_for_training"])
        self.assertFalse(result["eligible_for_gold_eval"])

    def test_unjudged_sanitizer_cannot_become_verified(self):
        self.assertIn("no_independent_audio_teacher", self.evaluate(audio_judged=False)["reasons"])

    def test_raw_teacher_agreement_does_not_hide_shabad_conflict(self):
        reasons = self.evaluate(label_decision="goldish_raw_caption",
                                model_corpus_shabad_id="SGGS:OTHER")["reasons"]
        self.assertIn("decisive_shabad_conflict", reasons)
        self.assertIn("raw_words_are_not_verified_canonical_line_ids", reasons)

    def test_multiple_line_window_requires_segmentation(self):
        result = audit.audit_window(self.row, [self.proposal, {
            **self.proposal, "candidate_line_id": "SGGS:SECOND"}],
            {"SGGS:L": {}, "SGGS:SECOND": {}})
        self.assertIn("multiple_line_candidates_require_segmentation", result["reasons"])

    def test_non_sggs_candidate_is_not_silently_mapped(self):
        result = audit.audit_window(self.row, [{**self.proposal, "candidate_line_id": "OTHER:L"}], {})
        self.assertIn("candidate_outside_sggs_index", result["reasons"])

    def test_one_sided_agreement_does_not_pass(self):
        result = self.evaluate(canonical_agreement={"model_coverage": 1, "source_coverage": .2})
        self.assertIn("insufficient_bidirectional_word_agreement", result["reasons"])

    def test_union_duration_does_not_count_overlapping_crops_twice(self):
        rows = [self.row, {**self.row, "start_seconds": 20, "end_seconds": 40},
                {**self.row, "video_id": "other"}]
        self.assertEqual(audit.unique_duration(rows), 70)

    def test_sampling_is_stable_under_input_reordering(self):
        rows = [{"video_id": "v", "legacy_decision": tier, "window_id": f"{tier}:{i}"}
                for tier in ("goldish_canonical", "provisional_sanitizer") for i in range(10)]
        self.assertEqual(audit.sample_windows(rows, 2, 9), audit.sample_windows(rows[::-1], 2, 9))
        self.assertEqual(len(audit.sample_windows(rows, 2, 9)), 4)

    def test_proposal_overlap_preserves_long_span_and_excludes_touching_edges(self):
        rows = [{"token_start_ms": 0, "token_end_ms": 100000},
                {"token_start_ms": 10000, "token_end_ms": 11000},
                {"token_start_ms": 20000, "token_end_ms": 21000}]
        index = audit.ProposalIndex(rows)
        self.assertEqual(index.overlapping(11, 20), rows[:1])
        self.assertEqual(index.overlapping(20, 21), [rows[0], rows[2]])

    def test_nonfinite_or_reversed_intervals_fail(self):
        for start, end in ((0, float("nan")), (10, 5), (-1, 2), (0, float("inf"))):
            with self.assertRaises(ValueError):
                audit.interval({**self.row, "start_seconds": start, "end_seconds": end})


if __name__ == "__main__":
    unittest.main()
