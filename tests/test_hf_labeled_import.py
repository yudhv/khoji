from __future__ import annotations

import json
import tempfile
import unittest
import wave
from pathlib import Path
from unittest.mock import patch

from khoji.hf_labeled_import import (
    build_corpus_lookup,
    import_hf_labeled_audio,
    import_local_parquet_labeled_audio,
)
from khoji.line_labels import load_line_label_rows
from khoji.recordings import load_recording_manifest


class HuggingFaceLabeledImportTests(unittest.TestCase):
    def test_imports_single_line_canonical_row_for_labeler_review(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            corpus_path = _write_corpus(root)
            source_audio = root / "source.wav"
            _write_wav(source_audio)
            manifest_path = root / "recordings" / "manifest.jsonl"
            rows = {
                "rows": [
                    {
                        "row": {
                            "audio": [{"src": source_audio.as_uri()}],
                            "clip_id": "video_00001",
                            "video_id": "video",
                            "duration_s": 3.25,
                            "start_s": 12.0,
                            "end_s": 15.25,
                            "final_text": "ਕਾਹੇ ਰੇ ਬਨ ਖੋਜਨ ਜਾਈ ॥",
                            "canonical_shabad_id": "ABC",
                            "canonical_line_ids": ["L001"],
                            "canonical_match_score": 0.99,
                            "decision": "matched",
                        }
                    }
                ]
            }

            with patch("khoji.hf_labeled_import.fetch_dataset_rows", return_value=rows):
                summary = import_hf_labeled_audio(
                    dataset="fixture/dataset",
                    corpus_path=corpus_path,
                    recording_manifest_path=manifest_path,
                    limit=1,
                )

            self.assertEqual(summary.imported, 1)
            self.assertEqual(summary.skipped, 0)
            recordings = load_recording_manifest(manifest_path)
            self.assertEqual(recordings[0].recording_id, "dataset_video_00001")
            self.assertEqual(recordings[0].shabad_id, "SGGS:ABC")
            self.assertEqual(recordings[0].source, "fixture/dataset")
            self.assertTrue((manifest_path.parent / recordings[0].audio_path).exists())

            labels = load_line_label_rows(manifest_path.parent / recordings[0].line_labels_path)
            self.assertEqual(labels[0]["line_id"], "SGGS:L001")
            self.assertEqual(labels[0]["start_s"], "0")
            self.assertEqual(labels[0]["end_s"], "3.25")
            self.assertEqual(labels[0]["include_in_eval"], "yes")
            self.assertIn("video_00001", labels[0]["notes"])

    def test_skips_multi_line_rows_by_default(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            corpus_path = _write_corpus(root)
            source_audio = root / "source.wav"
            _write_wav(source_audio)
            rows = {
                "rows": [
                    {
                        "row": {
                            "audio": [{"src": source_audio.as_uri()}],
                            "clip_id": "multi",
                            "duration_s": 2,
                            "canonical_line_ids": ["L001", "L002"],
                            "canonical_match_score": 1.0,
                        }
                    }
                ]
            }

            with patch("khoji.hf_labeled_import.fetch_dataset_rows", return_value=rows):
                summary = import_hf_labeled_audio(
                    dataset="fixture/dataset",
                    corpus_path=corpus_path,
                    recording_manifest_path=root / "manifest.jsonl",
                    limit=1,
                )

            self.assertEqual(summary.imported, 0)
            self.assertEqual(summary.skipped, 1)

    def test_imports_local_parquet_rows_with_embedded_audio_bytes(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            corpus_path = _write_corpus(root)
            source_audio = root / "source.wav"
            _write_wav(source_audio)
            rows = [
                {
                    "audio": {
                        "bytes": source_audio.read_bytes(),
                        "path": "clip.flac",
                    },
                    "clip_id": "local_00001",
                    "duration_s": 4.5,
                    "final_text": "ਕਾਹੇ ਰੇ ਬਨ ਖੋਜਨ ਜਾਈ ॥",
                    "canonical_shabad_id": "ABC",
                    "canonical_line_ids": ["L001"],
                    "canonical_match_score": 1.0,
                }
            ]

            with patch("khoji.hf_labeled_import.load_parquet_rows", return_value=rows):
                summary = import_local_parquet_labeled_audio(
                    parquet_path=root / "train-00000.parquet",
                    dataset="fixture/dataset",
                    corpus_path=corpus_path,
                    recording_manifest_path=root / "recordings" / "manifest.jsonl",
                    limit=1,
                )

            self.assertEqual(summary.imported, 1)
            recordings = load_recording_manifest(summary.manifest_path)
            audio_path = summary.manifest_path.parent / recordings[0].audio_path
            self.assertEqual(audio_path.read_bytes(), source_audio.read_bytes())

    def test_builds_original_id_lookup(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            corpus_path = _write_corpus(Path(directory))
            lookup = build_corpus_lookup(corpus_path)
            self.assertIn("ABC", lookup.shabads_by_original_id)
            self.assertIn("L001", lookup.lines_by_original_id)


def _write_corpus(root: Path) -> Path:
    corpus_path = root / "corpus.jsonl"
    corpus_path.write_text(
        json.dumps(
            {
                "shabad_id": "SGGS:ABC",
                "title": "Fixture Shabad",
                "metadata": {"original_shabad_id": "ABC"},
                "lines": [
                    {
                        "line_id": "SGGS:L001",
                        "order": 1,
                        "gurmukhi": "ਕਾਹੇ ਰੇ ਬਨ ਖੋਜਨ ਜਾਈ ॥",
                        "metadata": {
                            "original_line_id": "L001",
                            "translations": [
                                {
                                    "language": "Punjabi",
                                    "source": "Fixture",
                                    "text": "ਪੰਜਾਬੀ ਅਰਥ",
                                }
                            ],
                        },
                    },
                    {
                        "line_id": "SGGS:L002",
                        "order": 2,
                        "gurmukhi": "ਸਰਬ ਨਿਵਾਸੀ ਸਦਾ ਅਲੇਪਾ ॥",
                        "metadata": {"original_line_id": "L002"},
                    },
                ],
            },
            ensure_ascii=False,
        )
        + "\n",
        encoding="utf-8",
    )
    return corpus_path


def _write_wav(path: Path) -> None:
    with wave.open(str(path), "wb") as wav:
        wav.setnchannels(1)
        wav.setsampwidth(2)
        wav.setframerate(16000)
        wav.writeframes(b"\x00\x00" * 1600)
