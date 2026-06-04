from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from khoji.canonical_retrieval_manifest import (
    CanonicalRetrievalManifestError,
    build_canonical_retrieval_manifest,
    build_retrieval_evaluation_manifest,
    load_split_ids,
    write_canonical_retrieval_manifest,
)
from khoji.line_labels import write_line_label_rows


class CanonicalRetrievalManifestTests(unittest.TestCase):
    def test_builds_examples_from_recording_manifest_and_line_labels(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            recordings = root / "recordings"
            recordings.mkdir()
            manifest_path = recordings / "manifest.jsonl"
            label_path = recordings / "clip-1.line_labels.tsv"
            _write_manifest(
                manifest_path,
                [
                    {
                        "recording_id": "clip-1",
                        "shabad_id": "SGGS:A",
                        "audio_path": "audio/clip-1.flac",
                        "duration_ms": 5000,
                        "sha256": "abc",
                        "kind": "kirtan",
                        "split": "review",
                        "has_vocals": True,
                        "source": "fixture/source",
                        "notes": json.dumps(
                            {"video_id": "video-a", "dataset": "fixture/source"}
                        ),
                        "line_labels_path": "clip-1.line_labels.tsv",
                    },
                    {
                        "recording_id": "clip-2",
                        "shabad_id": "SGGS:B",
                        "audio_path": "audio/clip-2.flac",
                        "duration_ms": 1000,
                        "sha256": "def",
                        "kind": "kirtan",
                        "split": "review",
                        "has_vocals": True,
                        "source": "other/source",
                        "notes": json.dumps({"video_id": "video-b"}),
                    },
                ],
            )
            write_line_label_rows(
                [
                    _label_row(
                        segment_id="clip-1-001",
                        line_id="SGGS:L1",
                        shabad_id="SGGS:A",
                        start_s="0.25",
                        end_s="2.75",
                        notes=json.dumps({"video_id": "video-row"}),
                    ),
                    _label_row(
                        segment_id="clip-1-002",
                        line_id="SGGS:L2",
                        shabad_id="SGGS:A",
                        start_s="",
                        end_s="4.0",
                    ),
                    _label_row(
                        segment_id="clip-1-003",
                        line_id="SGGS:L3",
                        shabad_id="SGGS:A",
                        state="non_lexical",
                    ),
                    _label_row(
                        segment_id="clip-1-004",
                        line_id="SGGS:L4",
                        shabad_id="SGGS:A",
                        include_in_eval="no",
                    ),
                ],
                label_path,
            )

            manifest = build_retrieval_evaluation_manifest(
                manifest_path,
                source="fixture/source",
            )

            self.assertEqual(len(manifest.examples), 1)
            example = manifest.examples[0]
            self.assertEqual(example.example_id, "clip-1-001")
            self.assertEqual(example.recording_id, "clip-1")
            self.assertEqual(example.audio_path, str(recordings / "audio/clip-1.flac"))
            self.assertEqual(example.start_s, 0.25)
            self.assertEqual(example.end_s, 2.75)
            self.assertEqual(example.duration_s, 2.5)
            self.assertEqual(example.shabad_id, "SGGS:A")
            self.assertEqual(example.line_id, "SGGS:L1")
            self.assertEqual(example.video_id, "video-row")
            self.assertEqual(example.split, "review")
            self.assertEqual(example.source, "fixture/source")
            self.assertEqual(example.notes["dataset"], "fixture/source")

            self.assertEqual(
                manifest.coverage_counts,
                {
                    "examples_included": 1,
                    "label_rows_total": 4,
                    "labels_skipped_include_in_eval_false": 1,
                    "labels_skipped_missing_start_s": 1,
                    "labels_skipped_state_non_lexical": 1,
                    "recordings_considered": 1,
                    "recordings_skipped_source": 1,
                    "recordings_total": 2,
                },
            )

    def test_builds_canonical_manifest_with_gold_fields_and_coverage(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            recordings = root / "recordings"
            recordings.mkdir()
            manifest_path = recordings / "manifest.jsonl"
            label_path = recordings / "clip-1.line_labels.tsv"
            _write_manifest(
                manifest_path,
                [
                    {
                        "recording_id": "clip-1",
                        "shabad_id": "SGGS:A",
                        "audio_path": "audio/clip-1.flac",
                        "duration_ms": 5000,
                        "sha256": "abc",
                        "kind": "kirtan",
                        "split": "review",
                        "has_vocals": True,
                        "source": "fixture/source",
                        "notes": "",
                        "line_labels_path": "clip-1.line_labels.tsv",
                    },
                    {
                        "recording_id": "clip-missing",
                        "shabad_id": "SGGS:B",
                        "audio_path": "audio/clip-missing.flac",
                        "duration_ms": 1000,
                        "sha256": "def",
                        "kind": "kirtan",
                        "split": "review",
                        "has_vocals": True,
                        "source": "fixture/source",
                        "notes": "",
                    },
                ],
            )
            write_line_label_rows(
                [
                    _label_row(
                        segment_id="clip-1-001",
                        line_id="SGGS:L1",
                        shabad_id="SGGS:A",
                        start_s="0.25",
                        end_s="2.75",
                        notes=json.dumps({"video_id": "video-row"}),
                    ),
                    _label_row(
                        segment_id="clip-1-002",
                        line_id="SGGS:L2",
                        shabad_id="SGGS:A",
                        include_in_eval="no",
                        notes=json.dumps({"video_id": "video-row"}),
                    ),
                    _label_row(
                        segment_id="clip-1-003",
                        line_id="",
                        shabad_id="",
                        state="silence",
                        notes=json.dumps({"video_id": "video-row"}),
                    ),
                    _label_row(
                        segment_id="clip-1-004",
                        line_id="SGGS:L4",
                        shabad_id="SGGS:A",
                    ),
                ],
                label_path,
            )
            split_path = root / "split.json"
            split_path.write_text(
                json.dumps({"splits": {"train": [], "test": ["clip-1"]}}),
                encoding="utf-8",
            )

            manifest = build_canonical_retrieval_manifest(
                manifest_path,
                split_path=split_path,
            )

            self.assertEqual(len(manifest.examples), 1)
            example = manifest.examples[0]
            self.assertEqual(example.example_id, "clip-1:clip-1-001")
            self.assertEqual(example.gold_shabad_id, "SGGS:A")
            self.assertEqual(example.gold_line_id, "SGGS:L1")
            self.assertEqual(example.video_id, "video-row")
            self.assertEqual(example.split, "test")
            self.assertEqual(example.source, "fixture/source")
            self.assertEqual(manifest.coverage.recordings_total, 2)
            self.assertEqual(manifest.coverage.recordings_considered, 2)
            self.assertEqual(manifest.coverage.label_rows_total, 4)
            self.assertEqual(manifest.coverage.examples_included, 1)
            self.assertEqual(manifest.coverage.skipped_missing_label_files, 1)
            self.assertEqual(manifest.coverage.skipped_incomplete_labels, 1)
            self.assertEqual(manifest.coverage.skipped_non_line_labels, 1)
            self.assertEqual(manifest.coverage.skipped_non_eval_labels, 1)

            output_path = root / "canonical_manifest.json"
            write_canonical_retrieval_manifest(manifest, output_path)
            payload = json.loads(output_path.read_text(encoding="utf-8"))
            self.assertEqual(payload["examples"][0]["gold_line_id"], "SGGS:L1")
            self.assertEqual(payload["coverage"]["examples_included"], 1)

    def test_missing_video_id_can_be_required_or_allowed(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            recordings = Path(directory) / "recordings"
            recordings.mkdir()
            manifest_path = recordings / "manifest.jsonl"
            _write_manifest(
                manifest_path,
                [
                    {
                        "recording_id": "clip",
                        "shabad_id": "SGGS:A",
                        "audio_path": "audio/clip.flac",
                        "duration_ms": 1000,
                        "sha256": "abc",
                        "kind": "kirtan",
                        "split": "review",
                        "has_vocals": True,
                        "source": "fixture/source",
                        "notes": "",
                    },
                ],
            )
            write_line_label_rows(
                [
                    _label_row(
                        segment_id="clip-001",
                        line_id="SGGS:L1",
                        shabad_id="SGGS:A",
                    ),
                ],
                recordings / "clip.line_labels.tsv",
            )

            required = build_retrieval_evaluation_manifest(manifest_path)
            allowed = build_retrieval_evaluation_manifest(
                manifest_path,
                require_video_id=False,
            )

            self.assertEqual(required.examples, [])
            self.assertEqual(
                required.coverage_counts["recordings_skipped_missing_video_id"],
                1,
            )
            self.assertEqual(len(allowed.examples), 1)
            self.assertEqual(allowed.examples[0].video_id, "")

    def test_load_split_ids_rejects_invalid_shape(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "split.json"
            path.write_text(json.dumps({"splits": {"train": "bad", "test": []}}))

            with self.assertRaises(CanonicalRetrievalManifestError):
                load_split_ids(path)


def _write_manifest(path: Path, rows: list[dict]) -> None:
    path.write_text(
        "".join(json.dumps(row, separators=(",", ":")) + "\n" for row in rows),
        encoding="utf-8",
    )


def _label_row(
    *,
    segment_id: str,
    line_id: str,
    shabad_id: str,
    start_s: str = "0",
    end_s: str = "1",
    state: str = "line",
    include_in_eval: str = "yes",
    notes: str = "",
) -> dict[str, str]:
    return {
        "segment_id": segment_id,
        "recording_id": "clip-1",
        "audio_path": "audio/clip-1.flac",
        "shabad_id": shabad_id,
        "line_id": line_id,
        "line_order": "1",
        "start_s": start_s,
        "end_s": end_s,
        "state": state,
        "word_start_index": "",
        "word_end_index": "",
        "phrase_note": "",
        "segment_type": "vocal",
        "include_in_eval": include_in_eval,
        "text": "ਕਾਹੇ ਰੇ ਬਨ ਖੋਜਨ ਜਾਈ ॥",
        "punjabi_translation": "",
        "english_translation": "",
        "notes": notes,
    }


if __name__ == "__main__":
    unittest.main()
