from __future__ import annotations

import hashlib
import json
from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from khoji.label_repair_review import audio_path, review_state, save_review
from khoji.server import create_server


REPO = Path(__file__).resolve().parents[1]


class RepairReviewTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.base = Path(self.temp.name)
        self.root = self.base / "data/repairs"
        self.run = self.root / "pilot"
        self.run.mkdir(parents=True)
        self.clip = self.base / "data/clip.mp3"
        self.clip.write_bytes(b"test-audio-contents")
        self.windows = [{"window_id": "video:0-30", "clip_path": str(self.clip),
                         "audio_sha256": hashlib.sha256(self.clip.read_bytes()).hexdigest(),
                         "segments": [{"segment_id": "phrase-1", "status": "proposed_line",
                                       "candidate_line_ids": ["SGGS:L"]}]}]
        self.manifest = self.run / "repair_windows.jsonl"
        self.manifest.write_text(json.dumps(self.windows[0]) + "\n")
        self.sha = hashlib.sha256(self.manifest.read_bytes()).hexdigest()
        (self.run / "repair_summary.json").write_text(json.dumps({"repair_windows_sha256": self.sha}))
        self.payload = {"event_id": "event-0001", "run_id": "pilot", "window_id": "video:0-30",
                        "segment_id": "phrase-1", "decision": "line_correct", "timing": "not_checked",
                        "listened": True, "repair_windows_sha256": self.sha}

    def test_save_is_separate_idempotent_and_preserves_manifest(self):
        original = self.manifest.read_bytes()
        result = save_review(self.root, self.payload)
        self.assertEqual(result, save_review(self.root, self.payload))
        self.assertEqual(len((self.run / "human_audit.jsonl").read_text().splitlines()), 1)
        self.assertEqual(self.manifest.read_bytes(), original)
        self.assertFalse(result["review"]["eligible_for_gold_eval"])
        self.assertEqual(result["review"]["review_mode"], "proposal_assisted")
        self.assertIn("phrase-1", review_state(self.root)["reviews"])

    def test_duplicate_event_with_changed_content_is_rejected(self):
        save_review(self.root, self.payload)
        with self.assertRaises(ValueError):
            save_review(self.root, {**self.payload, "decision": "line_wrong"})

    def test_requires_listener_and_valid_ids_and_hash(self):
        for change in ({"listened": False}, {"repair_windows_sha256": "stale"},
                       {"segment_id": "missing"}, {"window_id": "missing"},
                       {"run_id": "../pilot"}, {"event_id": "bad"}, {"decision": "auto_correct"}):
            with self.assertRaises(ValueError):
                save_review(self.root, {**self.payload, **change})

    def test_wrong_line_cannot_have_confirmed_timing(self):
        with self.assertRaises(ValueError):
            save_review(self.root, {**self.payload, "decision": "line_wrong", "timing": "correct"})

    def test_changed_proposals_or_audio_fail_closed(self):
        with patch("khoji.label_repair_review.REPO_ROOT", self.base):
            self.assertEqual(audio_path(self.root, "pilot", "video:0-30"), self.clip.resolve())
            self.clip.write_bytes(b"changed")
            with self.assertRaises(ValueError):
                audio_path(self.root, "pilot", "video:0-30")
        self.manifest.write_text(self.manifest.read_text() + "\n")
        with self.assertRaises(ValueError):
            review_state(self.root)

    def test_empty_run_and_unknown_window_do_not_expose_files(self):
        with self.assertRaises(ValueError):
            review_state(self.base / "empty")
        with self.assertRaises(ValueError):
            audio_path(self.root, "pilot", "../../file")
        with self.assertRaises(ValueError):
            audio_path(self.root, "pilot", "video:0-30")

    def test_live_http_routes_and_audio_range(self):
        with patch("khoji.server.DEFAULT_REPAIR_ROOT", self.root), patch("khoji.label_repair_review.REPO_ROOT", self.base):
            server = create_server(corpus_path=REPO / "data/sample/shabads.jsonl", manifest_path=None, port=0)
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            base = f"http://127.0.0.1:{server.server_port}"
            try:
                with urlopen(base + "/repair-review") as response:
                    self.assertIn(b"Khoji Repair Audit", response.read())
                with urlopen(base + "/api/repair-review-state") as response:
                    state = json.load(response)
                url = base + state["windows"][0]["audio_url"]
                with urlopen(Request(url, headers={"Range": "bytes=0-3"})) as response:
                    self.assertEqual(response.status, 206)
                    self.assertEqual(response.read(), b"test")
                for headers in ({"Content-Type": "text/plain"},
                                {"Content-Type": "application/json", "Origin": "https://untrusted.example"}):
                    with self.assertRaises(HTTPError) as blocked:
                        urlopen(Request(base + "/api/repair-review", data=json.dumps(self.payload).encode(), headers=headers))
                    self.assertEqual(blocked.exception.code, 400)
                self.assertFalse((self.run / "human_audit.jsonl").exists())
                req = Request(base + "/api/repair-review", data=json.dumps(self.payload).encode(),
                              headers={"Content-Type": "application/json"})
                with urlopen(req) as response:
                    self.assertTrue(json.load(response)["ok"])
                with self.assertRaises(HTTPError) as error:
                    urlopen(base + "/api/repair-review-state?run_id=missing")
                self.assertEqual(error.exception.code, 400)
                with urlopen(base + "/api/health") as response:
                    self.assertTrue(json.load(response)["ok"])
            finally:
                server.shutdown()
                server.server_close()
                thread.join()


if __name__ == "__main__":
    unittest.main()
