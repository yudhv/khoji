from __future__ import annotations

import json
import unittest

from khoji.canonical_retrieval_reports import (
    SEEN_LINE_HELD_OUT_VIDEO_TRACK,
    UNSEEN_LINE_ZERO_SHOT_FULL_CORPUS_TRACK,
    build_canonical_retrieval_report,
    render_canonical_retrieval_markdown,
)


class CanonicalRetrievalReportTests(unittest.TestCase):
    def test_summarizes_seen_and_unseen_tracks_separately(self) -> None:
        report = build_canonical_retrieval_report(
            [
                {
                    "example_id": "seen-hit",
                    "track": SEEN_LINE_HELD_OUT_VIDEO_TRACK,
                    "gold_line_id": "L1",
                    "gold_shabad_id": "S1",
                    "predictions": [
                        {"line_id": "L1", "shabad_id": "S1", "score": 0.96},
                        {"line_id": "L2", "shabad_id": "S1", "score": 0.40},
                    ],
                },
                {
                    "example_id": "seen-wrong-confident",
                    "track": "seen",
                    "gold_line_id": "L2",
                    "gold_shabad_id": "S1",
                    "predictions": [
                        {"line_id": "L3", "shabad_id": "S2", "score": 0.93},
                        {"line_id": "L4", "shabad_id": "S3", "score": 0.70},
                        {"line_id": "L2", "shabad_id": "S1", "score": 0.65},
                    ],
                },
                {
                    "example_id": "unseen-shabad-hit",
                    "track": UNSEEN_LINE_ZERO_SHOT_FULL_CORPUS_TRACK,
                    "gold_line_id": "L9",
                    "gold_shabad_id": "S9",
                    "predictions": [
                        {"line_id": "L8", "shabad_id": "S9", "score": 0.82},
                    ],
                },
                {
                    "example_id": "unseen-hit",
                    "zero_shot": True,
                    "gold_line_id": "L10",
                    "gold_shabad_id": "S9",
                    "predictions": [
                        {"line_id": "L10", "shabad_id": "S9", "score": 0.88},
                    ],
                },
            ],
            false_confidence_threshold=0.9,
        )

        seen = report["tracks"][SEEN_LINE_HELD_OUT_VIDEO_TRACK]
        unseen = report["tracks"][UNSEEN_LINE_ZERO_SHOT_FULL_CORPUS_TRACK]

        self.assertEqual(seen["coverage"]["evaluated_examples"], 2)
        self.assertEqual(
            seen["line_top_k_accuracy"]["top_1"],
            {"correct": 1, "total": 2, "accuracy": 0.5},
        )
        self.assertEqual(
            seen["line_top_k_accuracy"]["top_3"],
            {"correct": 2, "total": 2, "accuracy": 1.0},
        )
        self.assertEqual(
            seen["shabad_top_k_accuracy"]["top_1"],
            {"correct": 1, "total": 2, "accuracy": 0.5},
        )
        self.assertEqual(
            seen["shabad_top_k_accuracy"]["top_3"],
            {"correct": 2, "total": 2, "accuracy": 1.0},
        )
        self.assertEqual(seen["false_confidence"]["wrong_confident_top1"], 1)
        self.assertEqual(seen["false_confidence"]["rate"], 0.5)

        self.assertEqual(unseen["coverage"]["evaluated_examples"], 2)
        self.assertEqual(unseen["line_top_k_accuracy"]["top_1"]["accuracy"], 0.5)
        self.assertEqual(unseen["shabad_top_k_accuracy"]["top_1"]["accuracy"], 1.0)
        self.assertEqual(unseen["false_confidence"]["wrong_confident_top1"], 0)

        self.assertEqual(report["overall"]["coverage"]["evaluated_examples"], 4)
        self.assertEqual(report["overall"]["false_confidence"]["wrong_confident_top1"], 1)

    def test_counts_prediction_coverage_and_exclusions(self) -> None:
        report = build_canonical_retrieval_report(
            [
                {
                    "example_id": "empty-output",
                    "line_seen_in_train": True,
                    "gold_line_id": "L1",
                    "gold_shabad_id": "S1",
                    "predictions": [],
                },
                {
                    "example_id": "excluded-silver-label",
                    "track": "seen",
                    "gold_line_id": "L2",
                    "gold_shabad_id": "S1",
                    "include_in_eval": "no",
                    "exclusion_reason": "low_silver_label_score",
                },
                {
                    "example_id": "missing-label",
                    "track": "unseen",
                    "gold_shabad_id": "S3",
                    "predictions": [{"line_id": "L3", "shabad_id": "S3", "score": 0.5}],
                },
                {
                    "example_id": "missing-track",
                    "gold_line_id": "L4",
                    "gold_shabad_id": "S4",
                    "predictions": [{"line_id": "L4", "shabad_id": "S4", "score": 0.5}],
                },
            ]
        )

        seen = report["tracks"][SEEN_LINE_HELD_OUT_VIDEO_TRACK]
        unseen = report["tracks"][UNSEEN_LINE_ZERO_SHOT_FULL_CORPUS_TRACK]

        self.assertEqual(seen["coverage"]["input_examples"], 2)
        self.assertEqual(seen["coverage"]["evaluated_examples"], 1)
        self.assertEqual(seen["coverage"]["with_predictions"], 0)
        self.assertEqual(seen["coverage"]["without_predictions"], 1)
        self.assertEqual(seen["coverage"]["prediction_coverage"], 0.0)
        self.assertEqual(seen["exclusions"], {"low_silver_label_score": 1})

        self.assertEqual(unseen["coverage"]["input_examples"], 1)
        self.assertEqual(unseen["coverage"]["evaluated_examples"], 0)
        self.assertEqual(unseen["exclusions"], {"missing_gold_line_id": 1})

        self.assertEqual(report["overall"]["coverage"]["input_examples"], 4)
        self.assertEqual(report["overall"]["coverage"]["evaluated_examples"], 1)
        self.assertEqual(report["overall"]["coverage"]["excluded_examples"], 3)
        self.assertEqual(
            report["overall"]["exclusions"],
            {
                "low_silver_label_score": 1,
                "missing_evaluation_track": 1,
                "missing_gold_line_id": 1,
            },
        )

    def test_renders_markdown_and_json_serializable_report(self) -> None:
        report = build_canonical_retrieval_report(
            [
                {
                    "example_id": "direct-prediction",
                    "track": "unseen-line / zero-shot full-corpus",
                    "gold_line_id": "L1",
                    "gold_shabad_id": "S1",
                    "predicted_line_id": "L1",
                    "predicted_shabad_id": "S1",
                    "score": "0.91",
                }
            ],
            top_ks=(1,),
            false_confidence_threshold=0.75,
        )

        json.dumps(report, ensure_ascii=False)
        markdown = render_canonical_retrieval_markdown(report)

        self.assertIn("# Canonical Retrieval Evaluation", markdown)
        self.assertIn("False-confidence threshold: 0.75", markdown)
        self.assertIn("Unseen-line / zero-shot full-corpus", markdown)
        self.assertIn("1/1 (100.0%)", markdown)
        self.assertIn("No excluded examples.", markdown)


if __name__ == "__main__":
    unittest.main()
