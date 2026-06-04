from __future__ import annotations

import importlib.util
import json
import math
import unittest
from dataclasses import dataclass
from pathlib import Path

from khoji.audio_features import (
    LOG_MEL_SUMMARY_FEATURE_DIM,
    AudioSpan,
    LogMelSummaryFeatureExtractor,
    feature_cache_key,
    feature_matrix,
    log_mel_summary_features_from_samples,
)


@dataclass(frozen=True)
class ExampleLike:
    example_id: str
    audio_path: str
    start_s: float
    end_s: float
    shabad_id: str
    line_id: str


class FakeNumpy:
    float64 = float

    def vstack(self, rows):
        return tuple(tuple(row) for row in rows)

    def empty(self, shape, *, dtype):
        rows, columns = shape
        return tuple(tuple(dtype() for _ in range(columns)) for _ in range(rows))


class DummyExtractor:
    cache_namespace = "dummy-v1"
    feature_dim = 2

    def cache_key(self, span: object) -> str:
        return feature_cache_key(span, namespace=self.cache_namespace)

    def extract_span(self, span: object) -> tuple[float, float]:
        return (span.start_s, span.end_s)


class AudioFeatureTests(unittest.TestCase):
    def test_cache_key_tracks_span_boundaries(self) -> None:
        span = AudioSpan(
            audio_path=Path("recordings/example.wav"),
            start_s=1.23456,
            end_s=4.56789,
            span_id="clip-1",
        )

        payload = json.loads(feature_cache_key(span, namespace="unit-test"))

        self.assertEqual(payload["namespace"], "unit-test")
        self.assertEqual(payload["audio_path"], "recordings/example.wav")
        self.assertEqual(payload["span_id"], "clip-1")
        self.assertEqual(payload["start_s"], "1.235")
        self.assertEqual(payload["end_s"], "4.568")
        self.assertNotEqual(
            feature_cache_key(span),
            feature_cache_key(AudioSpan(span.audio_path, start_s=1.235, end_s=4.568)),
        )

    def test_cache_key_supports_existing_example_shape(self) -> None:
        example = ExampleLike(
            example_id="segment-1",
            audio_path="clips/kirtan.wav",
            start_s=2.0,
            end_s=3.0,
            shabad_id="shabad-a",
            line_id="line-a",
        )
        changed_line = ExampleLike(
            example_id="segment-1",
            audio_path="clips/kirtan.wav",
            start_s=2.0,
            end_s=3.0,
            shabad_id="shabad-a",
            line_id="line-b",
        )

        payload = json.loads(LogMelSummaryFeatureExtractor().cache_key(example))

        self.assertTrue(payload["namespace"].startswith("logmel-summary-v1:"))
        self.assertEqual(payload["span_id"], "segment-1")
        self.assertEqual(payload["line_id"], "line-a")
        self.assertNotEqual(
            feature_cache_key(example),
            feature_cache_key(changed_line),
        )

    def test_feature_matrix_uses_injected_extractor(self) -> None:
        spans = [
            AudioSpan("first.wav", start_s=0.0, end_s=1.0),
            AudioSpan("second.wav", start_s=2.0, end_s=4.0),
        ]

        matrix = feature_matrix(spans, extractor=DummyExtractor(), np=FakeNumpy())

        self.assertEqual(matrix, ((0.0, 1.0), (2.0, 4.0)))

    @unittest.skipUnless(importlib.util.find_spec("numpy"), "numpy is not installed")
    def test_log_mel_summary_features_from_synthetic_samples(self) -> None:
        import numpy as np

        sample_rate = 16_000
        seconds = 1.0
        samples = np.array(
            [
                math.sin(2 * math.pi * 440 * sample_index / sample_rate)
                for sample_index in range(int(sample_rate * seconds))
            ],
            dtype=np.float32,
        )

        features = log_mel_summary_features_from_samples(samples, sample_rate, np=np)

        self.assertEqual(features.shape, (LOG_MEL_SUMMARY_FEATURE_DIM,))
        self.assertTrue(np.isfinite(features).all())
        self.assertAlmostEqual(float(features[-1]), seconds, places=3)


if __name__ == "__main__":
    unittest.main()
