from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from khoji.canonical_graph import CanonicalGurmukhiIndex
from khoji.gurmukhi_units import compile_gurmukhi_unit_records
from khoji.label_corrections import (
    CorrectionConflict, canonical_line, correction_examples, correction_state, save_correction,
)
from khoji.phase1 import Phase1Identifier
from khoji.server import create_server

REPO = Path(__file__).resolve().parents[1]


class LabelCorrectionTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name)
        self.root = self.base / "data/repairs"
        self.run = self.root / "pilot"
        self.run.mkdir(parents=True)
        self.clip = self.base / "data/clip.mp3"
        self.clip.write_bytes(b"fixture-audio")
        source = json.loads((REPO / "data/sample/shabads.jsonl").read_text().splitlines()[1])
        source["shabad_id"] = "SGGS:TEST"
        for i, line in enumerate(source["lines"]):
            line["line_id"] = f"SGGS:L{i}"
        duplicate = {**source["lines"][0], "line_id": "SGGS:DUP", "order": 5}
        source["lines"].append(duplicate)
        self.corpus = self.base / "corpus.jsonl"
        self.corpus.write_text(json.dumps(source))
        identifier = Phase1Identifier(self.corpus, None)
        self.index = CanonicalGurmukhiIndex(compile_gurmukhi_unit_records(identifier.shabads))
        candidate = canonical_line(self.index.by_line_id["SGGS:L0"])
        self.window = {"window_id": "video:100-130", "video_id": "video", "start_seconds": 100,
                       "end_seconds": 130, "decoded_duration_seconds": 29.98,
                       "clip_path": str(self.clip), "audio_sha256": hashlib.sha256(self.clip.read_bytes()).hexdigest(),
                       "segments": [{"segment_id": "phrase-1", "status": "proposed_line",
                                     "candidate_line_ids": ["SGGS:L0"], "candidates": [candidate],
                                     "relative_start_seconds": 2, "relative_end_seconds": 10}]}
        self.manifest = self.run / "repair_windows.jsonl"
        self.manifest.write_text(json.dumps(self.window) + "\n")
        self.sha = hashlib.sha256(self.manifest.read_bytes()).hexdigest()
        (self.run / "repair_summary.json").write_text(json.dumps({"repair_windows_sha256": self.sha}))
        self.corpus_sha = hashlib.sha256(self.corpus.read_bytes()).hexdigest()
        self.payload = {"event_id": "edit-0001", "run_id": "pilot", "window_id": self.window["window_id"],
                        "segment_id": "phrase-1", "expected_revision": None, "action": "correct",
                        "repair_windows_sha256": self.sha, "assignment": "line", "line_id": "SGGS:L1",
                        "start_seconds": 3, "end_seconds": 9, "listened": True,
                        "timing_verified": True, "audio_kind": "kirtan", "negative_line_ids": []}
        patcher = patch("khoji.label_repair_review.REPO_ROOT", self.base)
        patcher.start()
        self.addCleanup(patcher.stop)

    def save(self, **changes):
        return save_correction(self.root, {**self.payload, **changes}, self.index, self.corpus_sha)["correction"]

    def test_before_after_server_canonical_and_original_evidence_preserved(self):
        original = self.manifest.read_bytes()
        event = self.save(gurmukhi="client text must not be trusted")
        self.assertEqual(event["before"]["candidates"][0]["line_id"], "SGGS:L0")
        self.assertEqual(event["after"]["candidates"][0], canonical_line(self.index.by_line_id["SGGS:L1"]))
        self.assertEqual(event["source_audio_sha256"], self.window["audio_sha256"])
        self.assertEqual(event["canonical_corpus_sha256"], self.corpus_sha)
        self.assertEqual(event["source_segment"], self.window["segments"][0])
        self.assertEqual(original, self.manifest.read_bytes())
        self.assertFalse((self.run / "human_audit.jsonl").exists())
        state = correction_state(self.root, "pilot", self.index)
        self.assertEqual(state["corrections"][self.window["window_id"]]["phrase-1"], event)
        self.assertEqual(len(state["correction_shabads"]["SGGS:TEST"]), 5)

    def test_idempotent_retry_and_changed_request_collision(self):
        event = self.save()
        self.assertEqual(self.save(), event)
        self.assertEqual(len((self.run / "human_corrections.jsonl").read_text().splitlines()), 1)
        with self.assertRaises(CorrectionConflict):
            self.save(note="different")

    def test_before_retains_original_timing_even_beyond_decoded_clip_end(self):
        self.window["segments"][0]["relative_end_seconds"] = 30
        self.manifest.write_text(json.dumps(self.window) + "\n")
        self.sha = hashlib.sha256(self.manifest.read_bytes()).hexdigest()
        (self.run / "repair_summary.json").write_text(json.dumps({"repair_windows_sha256": self.sha}))
        event = self.save(repair_windows_sha256=self.sha)
        self.assertEqual(event["before"]["end_seconds"], 30)
        self.assertEqual(event["after"]["end_seconds"], 9)

    def test_stale_revision_does_not_overwrite_and_concurrent_writes_have_one_winner(self):
        def attempt(number):
            try:
                return self.save(event_id=f"concurrent-{number}")
            except CorrectionConflict:
                return None
        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(attempt, [1, 2]))
        self.assertEqual(sum(r is not None for r in results), 1)
        with self.assertRaises(CorrectionConflict):
            self.save()

    def test_undo_is_append_only_restores_exact_snapshot_and_removes_examples(self):
        event = self.save(negative_line_ids=["SGGS:L0"])
        undo = self.save(event_id="undo-0001", action="undo", expected_revision=event["event_id"])
        self.assertEqual(undo["after"], event["before"])
        self.assertEqual(undo["undo_of_event_id"], event["event_id"])
        self.assertEqual(len(correction_state(self.root, "pilot", self.index)["correction_history"]), 2)
        self.assertEqual(correction_examples(self.root, "pilot", self.index)["examples"], [])
        with self.assertRaises(ValueError):
            self.save(event_id="undo-0002", action="undo", expected_revision=undo["event_id"])

    def test_superseded_positive_negative_examples_do_not_leak(self):
        event = self.save(negative_line_ids=["SGGS:L0"])
        second = self.save(event_id="edit-0002", expected_revision=event["event_id"], line_id="SGGS:L2")
        examples = correction_examples(self.root, "pilot", self.index)["examples"]
        self.assertEqual(len(examples), 1)
        self.assertEqual(examples[0]["event_id"], second["event_id"])
        self.assertEqual(examples[0]["negative_line_ids"], [])
        self.assertEqual(examples[0]["recording_start_seconds"], 103)
        self.assertFalse(examples[0]["eligible_for_gold_eval"])
        self.assertFalse(examples[0]["eligible_for_training"])

    def test_negatives_are_explicit_and_text_equivalence_is_protected(self):
        for change in ({"negative_line_ids": ["SGGS:L2"]}, {"negative_line_ids": "SGGS:L0"},
                       {"line_id": "SGGS:L0", "negative_line_ids": ["SGGS:L0"]},
                       {"line_id": "SGGS:DUP", "negative_line_ids": ["SGGS:L0"]}):
            with self.assertRaises(ValueError):
                self.save(**change)
        self.save(negative_line_ids=["SGGS:L0"])
        self.assertEqual(correction_examples(self.root, "pilot", self.index)["examples"][0]["negative_line_ids"], ["SGGS:L0"])

    def test_unknowns_are_not_positive_and_new_intervals_are_undoable(self):
        event = self.save(segment_id="manual:new-interval", assignment="uncertain", line_id="", timing_verified=False,
                          start_seconds=11, end_seconds=15)
        self.assertIsNone(event["before"])
        self.assertEqual(correction_examples(self.root, "pilot", self.index)["examples"], [])
        undo = self.save(event_id="undo-0001", segment_id="manual:new-interval", action="undo", expected_revision=event["event_id"])
        self.assertIsNone(undo["after"])

    def test_validation_boundaries_ids_scope_and_explicit_listening(self):
        for change in ({"start_seconds": -1}, {"end_seconds": 30}, {"start_seconds": 10, "end_seconds": 2},
                       {"start_seconds": float("nan")}, {"start_seconds": True}, {"end_seconds": "9"},
                       {"line_id": "SGGS:missing"}, {"line_id": "DGB:L0"}, {"listened": False},
                       {"assignment": "uncertain", "line_id": ""}, {"audio_kind": "auto"},
                       {"assignment": []}, {"audio_kind": {}}, {"action": []},
                       {"window_id": "missing"}, {"segment_id": "missing"}, {"run_id": "../pilot"},
                       {"note": "n" * 2001}, {"expected_revision": "stale"}, {"repair_windows_sha256": "stale"}):
            with self.subTest(change=change), self.assertRaises(ValueError):
                self.save(**change)

    def test_actual_audio_and_manifest_hash_checked(self):
        self.clip.write_bytes(b"changed-audio")
        with self.assertRaises(ValueError):
            self.save()
        self.clip.write_bytes(b"fixture-audio")
        self.manifest.write_text(self.manifest.read_text() + "\n")
        with self.assertRaises(ValueError):
            self.save()

    def split(self, **changes):
        return self.save(action="split", expected_window_revision=None, parts=[
            {**self.payload, "start_seconds": 2, "end_seconds": 6},
            {**self.payload, "line_id": "SGGS:L2", "start_seconds": 6, "end_seconds": 10}], **changes)

    def test_split_is_atomic_idempotent_and_undo_restores_both_sides(self):
        original = self.manifest.read_bytes()
        event = self.split()
        self.assertEqual(self.split(), event)
        self.assertEqual(len(event["changes"]), 2)
        heads = correction_state(self.root, "pilot", self.index)["corrections"][self.window["window_id"]]
        self.assertEqual(heads["phrase-1"]["after"]["end_seconds"], 6)
        self.assertEqual(heads["manual:edit-0001"]["after"]["start_seconds"], 6)
        self.assertEqual(len(correction_examples(self.root, "pilot", self.index)["examples"]), 2)
        undo = self.save(action="undo", event_id="undo-split", expected_revision=event["event_id"])
        self.assertEqual(undo["changes"][0]["after"], event["before"])
        self.assertIsNone(undo["changes"][1]["after"])
        self.assertEqual(original, self.manifest.read_bytes())

    def test_split_undo_cannot_erase_a_later_child_edit(self):
        self.split()
        self.save(event_id="child-edit", segment_id="manual:edit-0001", expected_revision="edit-0001",
                  start_seconds=6, end_seconds=10)
        with self.assertRaises(CorrectionConflict):
            self.save(action="undo", event_id="undo-split", expected_revision="edit-0001")

    def test_split_invalid_boundary_leaves_no_partial_edits(self):
        with self.assertRaises(ValueError):
            self.save(action="split", expected_window_revision=None,
                      parts=[{**self.payload, "end_seconds": 5}, {**self.payload, "start_seconds": 6}])
        self.assertEqual(correction_state(self.root, "pilot", self.index)["correction_history"], [])

    def test_replace_requires_confirmation_and_undo_restores_original(self):
        args = {"segment_id": "manual:new-interval", "start_seconds": 0, "end_seconds": 20,
                "expected_window_revision": None}
        with self.assertRaises(ValueError):
            self.save(**args)
        event = self.save(**args, replace_segment_ids=["phrase-1"])
        self.assertIsNone(event["changes"][1]["after"])
        undo = self.save(event_id="undo-replace", action="undo", segment_id=args["segment_id"], expected_revision=event["event_id"])
        self.assertIsNone(undo["changes"][0]["after"])
        self.assertEqual(undo["changes"][1]["after"]["candidates"][0]["line_id"], "SGGS:L0")

    def test_partial_replacement_cannot_delete_uncovered_audio(self):
        with self.assertRaisesRegex(ValueError, "outside this span"):
            self.save(segment_id="manual:new-interval", start_seconds=5, end_seconds=20,
                      expected_window_revision=None, replace_segment_ids=["phrase-1"])

    def test_merge_requires_same_label_and_explicit_gap_confirmation(self):
        self.save(line_id="SGGS:L0", start_seconds=2, end_seconds=10)
        self.save(event_id="add-next", segment_id="manual:new-interval", line_id="SGGS:L0", start_seconds=12, end_seconds=18)
        args = {"event_id": "merge-001", "action": "merge", "expected_revision": "edit-0001",
                "expected_window_revision": "add-next", "merge_segment_id": "manual:new-interval"}
        with self.assertRaisesRegex(ValueError, "confirm the gap"):
            self.save(**args)
        event = self.save(**args, confirm_gap=True)
        self.assertEqual(event["after"]["start_seconds"], 2)
        self.assertEqual(event["after"]["end_seconds"], 18)
        self.assertEqual(event["after"]["candidates"][0]["line_id"], "SGGS:L0")
        self.assertIsNone(event["changes"][1]["after"])
        undo = self.save(action="undo", event_id="undo-merge", expected_revision="merge-001")
        self.assertEqual(undo["changes"][1]["after"]["start_seconds"], 12)

    def test_merge_different_labels_and_stale_window_are_rejected(self):
        self.split()
        args = {"action": "merge", "event_id": "merge-001", "expected_revision": "edit-0001",
                "expected_window_revision": "edit-0001", "merge_segment_id": "manual:edit-0001"}
        with self.assertRaisesRegex(ValueError, "same label"):
            self.save(**args)
        with self.assertRaises(CorrectionConflict):
            self.save(**{**args, "expected_window_revision": None})

    def test_categories_do_not_become_canonical_positives_or_automatic_negatives(self):
        previous = None
        for i, (assignment, source) in enumerate([
            ("outside_sggs", "ardaas"), ("outside_sggs", "dasam_granth"),
            ("outside_sggs", "bhai_gurdas_vaaran"), ("outside_sggs", "other"),
            ("unclear_audio", ""), ("waheguru_chant", "")]):
            event = self.save(event_id=f"category-{i}", expected_revision=previous,
                              assignment=assignment, outside_source=source, line_id="", timing_verified=False)
            previous = event["event_id"]
            exported = correction_examples(self.root, "pilot", self.index)
            self.assertEqual(exported["examples"], [])
            item = exported["category_examples"][0]
            self.assertEqual(item["assignment"], assignment)
            self.assertEqual(item["outside_source"], source)
            self.assertEqual(item["chant_text"], "ਵਾਹਿਗੁਰੂ" if assignment == "waheguru_chant" else "")
            self.assertFalse(item["use_as_sggs_negative"])
            self.assertFalse(item["eligible_for_training"])

    def test_invalid_category_combinations_are_rejected(self):
        for changes in [{"assignment": "outside_sggs", "line_id": "", "outside_source": "missing"},
                        {"assignment": "unclear_audio", "line_id": "", "timing_verified": True},
                        {"outside_source": "ardaas"}, {"outside_source": []}, {"assignment": "waheguru_chant"}]:
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                self.save(**changes)
    def test_http_contract_security_conflict_and_export(self):
        with patch("khoji.server.DEFAULT_REPAIR_ROOT", self.root):
            server = create_server(corpus_path=self.corpus, manifest_path=None, port=0)
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            base = f"http://127.0.0.1:{server.server_port}"
            try:
                def post(payload, headers=None):
                    return urlopen(Request(base + "/api/repair-correction", data=json.dumps(payload).encode(),
                                           headers=headers or {"Content-Type": "application/json"}))
                for headers in ({"Content-Type": "text/plain"}, {"Content-Type": "application/json", "Origin": "https://elsewhere.example"}):
                    with self.assertRaises(HTTPError) as caught:
                        post(self.payload, headers)
                    self.assertEqual(caught.exception.code, 400)
                with urlopen(base + "/api/canonical-shabad?shabad_id=SGGS:TEST") as response:
                    self.assertEqual(len(json.load(response)["lines"]), 5)
                with post(self.payload) as response:
                    self.assertEqual(json.load(response)["correction"]["after"]["candidates"][0]["line_id"], "SGGS:L1")
                with self.assertRaises(HTTPError) as caught:
                    post({**self.payload, "event_id": "edit-0002"})
                self.assertEqual(caught.exception.code, 409)
                with urlopen(base + "/api/repair-review-state?run_id=pilot") as response:
                    state = json.load(response)
                    self.assertEqual(len(state["correction_history"]), 1)
                    self.assertEqual(state["windows"][0]["segments"], self.window["segments"])
                with urlopen(base + "/api/repair-correction-examples?run_id=pilot") as response:
                    self.assertEqual(len(json.load(response)["examples"]), 1)
            finally:
                server.shutdown(); server.server_close(); thread.join()


if __name__ == "__main__":
    unittest.main()
