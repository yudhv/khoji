from __future__ import annotations

import importlib.util
from pathlib import Path
import unittest

try:
    import numpy as np
except ImportError:
    np = None

spec = importlib.util.spec_from_file_location(
    "embeddinggemma2_eval", Path(__file__).resolve().parents[1] / "scripts/evaluate_embeddinggemma2.py"
)
evaluation = importlib.util.module_from_spec(spec)
spec.loader.exec_module(evaluation)


@unittest.skipIf(np is None, "numpy is optional")
class EmbeddingGemmaEvaluationTests(unittest.TestCase):
    def test_oracle_shabad_does_not_change_global_ranking(self):
        targets = [
            {"line_id": "wrong", "shabad_id": "other", "normalized_gurmukhi": "wrong"},
            {"line_id": "right", "shabad_id": "known", "normalized_gurmukhi": "right"},
        ]
        result = evaluation.rank_prediction(np.array([.9, .7]), targets,
                                            {"line_id": "right", "shabad_id": "known"}, np)
        self.assertEqual(result["line_rank"], 2)
        self.assertEqual(result["shabad_rank"], 2)
        self.assertEqual(result["known_shabad_line_rank"], 1)
        self.assertEqual(result["top_lines"][0]["line_id"], "wrong")

    def test_identical_text_has_separate_occurrence_and_text_metrics(self):
        targets = [
            {"line_id": "a", "shabad_id": "one", "normalized_gurmukhi": "same"},
            {"line_id": "b", "shabad_id": "two", "normalized_gurmukhi": "same"},
        ]
        result = evaluation.rank_prediction(np.array([.8, .8]), targets,
                                            {"line_id": "b", "shabad_id": "two"}, np)
        self.assertEqual(result["line_rank"], 2)
        self.assertEqual(result["text_equivalent_rank"], 1)
        self.assertEqual(result["top1_top2_margin"], 0)

    def test_silver_scores_do_not_inflate_manual_scores(self):
        common = dict(recording_id="a", line_id="line", line_rank=1, text_equivalent_rank=1,
                      shabad_rank=1, known_shabad_line_rank=1, embedding_s=.5)
        scores = evaluation.summarize([
            {**common, "label_tier": "manual_local", "line_rank": 10},
            {**common, "recording_id": "b", "label_tier": "silver_caption"},
        ], np)
        self.assertEqual(scores["manual_local"]["line_top1"], 0)
        self.assertEqual(scores["silver_caption"]["line_top1"], 1)

    def test_shabad_rank_deduplicates_lines_from_same_shabad(self):
        targets = [
            {"line_id": "a", "shabad_id": "one", "normalized_gurmukhi": "a"},
            {"line_id": "b", "shabad_id": "one", "normalized_gurmukhi": "b"},
            {"line_id": "c", "shabad_id": "two", "normalized_gurmukhi": "c"},
        ]
        result = evaluation.rank_prediction(np.array([.9, .8, .7]), targets,
                                            {"line_id": "c", "shabad_id": "two"}, np)
        self.assertEqual(result["line_rank"], 3)
        self.assertEqual(result["shabad_rank"], 2)


if __name__ == "__main__":
    unittest.main()
