from __future__ import annotations

import json
import os
import io
import shutil
import wave
import tempfile
import threading
import unittest
from pathlib import Path
from urllib.request import Request, urlopen

from khoji.canonical_graph import CanonicalGurmukhiIndex
from khoji.gurmukhi_units import compile_gurmukhi_unit_records
from khoji.models import Line, Shabad
from khoji.phase1 import BenchmarkClip, sha256_file
from khoji.server import DEFAULT_STATIC_DIR, _caption_phrase_review_proposals, create_server
from khoji.youtube_caption_teacher import SOURCE_TYPE as YOUTUBE_CAPTION_TEACHER_SOURCE


class ServerTests(unittest.TestCase):
    def test_caption_phrase_review_proposals_find_true_line_across_full_corpus(self) -> None:
        canonical_index = CanonicalGurmukhiIndex(
            compile_gurmukhi_unit_records(
                [
                    Shabad(
                        shabad_id="SGGS:U0B",
                        title="Expected",
                        lines=(
                            Line(
                                shabad_id="SGGS:U0B",
                                line_id="SGGS:TVYR",
                                order=2,
                                gurmukhi="ਜਾ ਤੂ ਮੇਰੈ ਵਲਿ ਹੈ; ਤਾ ਕਿਆ ਮੁਹਛੰਦਾ ॥",
                            ),
                        ),
                    ),
                    Shabad(
                        shabad_id="SGGS:VMD",
                        title="Wrong dominant",
                        lines=(
                            Line(
                                shabad_id="SGGS:VMD",
                                line_id="SGGS:S5B7",
                                order=2,
                                gurmukhi="ਕਲਿ ਘੋਰ ਸਮੁਦ੍ਰ ਮੈ ਬੂਡਤ ਥੇ ਕਬਹੂ ਮਿਟਿ ਹੈ ਨਹੀ ਰੇ ਪਛੁਤਾਯਉ ॥",
                            ),
                        ),
                    ),
                ]
            )
        )
        token_rows = [
            {
                "token_id": f"vid:pa-orig:{index:06d}",
                "video_id": "vid",
                "language": "pa-orig",
                "token_text": word,
                "normalized_text": word,
                "start_ms": 47000 + (index * 400),
                "end_ms": 47400 + (index * 400),
                "event_index": 11,
                "token_index": index,
                "event_text": "ਜਾ ਤੂ ਮੇਰੈ ਵਲ ਹੈ",
            }
            for index, word in enumerate(["ਜਾ", "ਤੂ", "ਮੇਰੈ", "ਵਲ", "ਹੈ"])
        ]

        proposals = _caption_phrase_review_proposals(token_rows, canonical_index)

        self.assertEqual(len(proposals), 1)
        self.assertEqual(proposals[0]["status"], "phrase_match")
        self.assertEqual(proposals[0]["candidate_shabad_id"], "SGGS:U0B")
        self.assertEqual(proposals[0]["candidate_line_id"], "SGGS:TVYR")
        self.assertEqual(proposals[0]["word_start_index"], 0)
        self.assertEqual(proposals[0]["word_end_index"], 5)
        self.assertEqual(
            proposals[0]["canonical_words"],
            ["ਜਾ", "ਤੂ", "ਮੇਰੈ", "ਵਲਿ", "ਹੈ"],
        )
        self.assertEqual(proposals[0]["review_tier"], "review_only")
        self.assertFalse(proposals[0]["training_candidate"])

    def test_caption_phrase_review_proposals_spelling_insensitive_matching(self) -> None:
        canonical_index = CanonicalGurmukhiIndex(
            compile_gurmukhi_unit_records(
                [
                    Shabad(
                        shabad_id="SGGS:MNB",
                        title="Svaiyay Fourth Mehl",
                        lines=(
                            Line(
                                shabad_id="SGGS:MNB",
                                line_id="SGGS:B1K8",
                                order=1,
                                gurmukhi="ਹਮ ਅਵਗੁਣਿ ਭਰੇ. ਏਕੁ ਗੁਣੁ ਨਾਹੀ; ਅੰਮ੍ਰਿਤੁ ਛਾਡਿ. ਬਿਖੈ ਬਿਖੁ ਖਾਈ ॥",
                            ),
                        ),
                    ),
                ]
            )
        )
        token_rows = [
            {
                "token_id": f"vid:pa-orig:{index:06d}",
                "video_id": "vid",
                "language": "pa-orig",
                "token_text": word,
                "normalized_text": word,
                "start_ms": 10000 + (index * 400),
                "end_ms": 10400 + (index * 400),
                "event_index": 5,
                "token_index": index,
                "event_text": "ਇਕ ਗੁਣ ਨਾਹੀ",
            }
            for index, word in enumerate(["ਇਕ", "ਗੁਣ", "ਨਾਹੀ"])
        ]

        proposals = _caption_phrase_review_proposals(token_rows, canonical_index)

        self.assertEqual(len(proposals), 1)
        self.assertEqual(proposals[0]["status"], "phrase_match")
        self.assertEqual(proposals[0]["candidate_shabad_id"], "SGGS:MNB")
        self.assertEqual(proposals[0]["candidate_line_id"], "SGGS:B1K8")
        self.assertEqual(proposals[0]["word_start_index"], 3)
        self.assertEqual(proposals[0]["word_end_index"], 6)
        self.assertEqual(
            proposals[0]["canonical_words"],
            ["ਏਕੁ", "ਗੁਣੁ", "ਨਾਹੀ"],
        )

    def test_caption_phrase_review_spans_suffix_phrase_inside_line(self) -> None:
        canonical_index = CanonicalGurmukhiIndex(
            compile_gurmukhi_unit_records(
                [
                    Shabad(
                        shabad_id="SGGS:VMD",
                        title="Expected",
                        lines=(
                            Line(
                                shabad_id="SGGS:VMD",
                                line_id="SGGS:8WORDS",
                                order=5,
                                gurmukhi="ਤੁਧੁ ਸਭੁ ਕਿਛੁ ਮੈਨੋ ਸਉਪਿਆ ਜਾ ਤੇਰਾ ਬੰਦਾ ॥",
                            ),
                        ),
                    ),
                ]
            )
        )
        token_rows = [
            {
                "token_id": f"vid:pa:{index:06d}",
                "video_id": "vid",
                "language": "pa",
                "token_text": word,
                "normalized_text": word,
                "start_ms": 10000 + (index * 400),
                "end_ms": 10400 + (index * 400),
                "event_index": 7,
                "token_index": index,
                "event_text": "ਜਾ ਤੇਰਾ ਬੰਦਾ",
            }
            for index, word in enumerate(["ਜਾ", "ਤੇਰਾ", "ਬੰਦਾ"])
        ]

        proposals = _caption_phrase_review_proposals(token_rows, canonical_index)

        self.assertEqual(len(proposals), 1)
        self.assertEqual(proposals[0]["candidate_line_id"], "SGGS:8WORDS")
        self.assertEqual(proposals[0]["word_start_index"], 5)
        self.assertEqual(proposals[0]["word_end_index"], 8)
        self.assertEqual(proposals[0]["canonical_words"], ["ਜਾ", "ਤੇਰਾ", "ਬੰਦਾ"])

    def test_caption_phrase_review_keeps_outside_line_despite_local_context(self) -> None:
        canonical_index = CanonicalGurmukhiIndex(
            compile_gurmukhi_unit_records(
                [
                    Shabad(
                        shabad_id="SGGS:OUT",
                        title="Outside inserted line",
                        lines=(
                            Line(
                                shabad_id="SGGS:OUT",
                                line_id="SGGS:OUT1",
                                order=1,
                                gurmukhi="ਬਾਹਰਲੀ ਲਾਈਨ ਨਿਰਾਲੀ ਹੈ ॥",
                            ),
                        ),
                    ),
                    Shabad(
                        shabad_id="SGGS:DOM",
                        title="Nearby dominant shabad",
                        lines=(
                            Line(
                                shabad_id="SGGS:DOM",
                                line_id="SGGS:DOM1",
                                order=1,
                                gurmukhi="ਨੇੜਲਾ ਸਬਦ ਚਲਦਾ ਹੈ ॥",
                            ),
                            Line(
                                shabad_id="SGGS:DOM",
                                line_id="SGGS:DOM2",
                                order=2,
                                gurmukhi="ਬਾਹਰਲੀ ਲਾਈਨ ਨਿਆਰੀ ਹੈ ॥",
                            ),
                        ),
                    ),
                ]
            )
        )

        token_rows = []
        for event_index, start_ms, words in [
            (1, 10000, ["ਨੇੜਲਾ", "ਸਬਦ", "ਚਲਦਾ", "ਹੈ"]),
            (2, 14000, ["ਨੇੜਲਾ", "ਸਬਦ", "ਚਲਦਾ", "ਹੈ"]),
            (3, 18000, ["ਨੇੜਲਾ", "ਸਬਦ", "ਚਲਦਾ", "ਹੈ"]),
            (4, 22000, ["ਬਾਹਰਲੀ", "ਲਾਈਨ", "ਨਿਰਾਲੀ", "ਹੈ"]),
        ]:
            event_text = " ".join(words)
            for offset, word in enumerate(words):
                token_rows.append(
                    {
                        "token_id": f"vid:pa:{event_index:06d}:{offset:02d}",
                        "video_id": "vid",
                        "language": "pa",
                        "token_text": word,
                        "normalized_text": word,
                        "start_ms": start_ms + (offset * 300),
                        "end_ms": start_ms + 300 + (offset * 300),
                        "event_index": event_index,
                        "token_index": (event_index * 10) + offset,
                        "event_text": event_text,
                    }
                )

        proposals = _caption_phrase_review_proposals(token_rows, canonical_index)
        outside = next(
            proposal
            for proposal in proposals
            if proposal["raw_caption_words"] == ["ਬਾਹਰਲੀ", "ਲਾਈਨ", "ਨਿਰਾਲੀ", "ਹੈ"]
        )

        self.assertEqual(outside["candidate_shabad_id"], "SGGS:OUT")
        self.assertEqual(outside["candidate_line_id"], "SGGS:OUT1")
        self.assertEqual(outside["context_shabad_id"], "SGGS:DOM")
        self.assertNotIn("context_candidate_switch", outside["alignment_reason"])
        dominant_options = [
            option
            for option in outside["candidate_options"]
            if option["shabad_id"] == "SGGS:DOM"
        ]
        self.assertTrue(dominant_options)
        self.assertGreater(dominant_options[0]["context_bonus"], 0.0)

    def test_serves_html_and_identifies_multipart_audio(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            corpus_path = _write_corpus_fixture(root)
            manifest_path, audio_path = _write_manifest_fixture(root)
            recording_manifest_path = _write_recording_manifest_fixture(root, audio_path)
            calibration_root = _write_calibration_fixture(root)
            server = create_server(
                corpus_path=corpus_path,
                manifest_path=manifest_path,
                host="127.0.0.1",
                port=0,
                static_dir=DEFAULT_STATIC_DIR,
                recording_manifest_path=recording_manifest_path,
                calibration_root=calibration_root,
            )
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            try:
                base_url = f"http://127.0.0.1:{server.server_port}"
                html = urlopen(f"{base_url}/", timeout=5).read().decode("utf-8")
                self.assertIn("micButton", html)
                self.assertIn("mediaPlayer", html)
                self.assertIn("Add media", html)
                self.assertIn("transcriptView", html)
                self.assertIn("searchTranscript", html)
                app_js = urlopen(f"{base_url}/app.js", timeout=5).read().decode("utf-8")
                self.assertIn("mic-recording.webm", app_js)
                self.assertIn("renderTranscript", app_js)
                self.assertIn("start_s: start", app_js)
                self.assertNotIn("live-window.webm", app_js)

                response = _post_multipart_audio(
                    f"{base_url}/api/identify-audio",
                    audio_path.read_bytes(),
                )
                self.assertEqual(response["status"], "identified")
                self.assertEqual(response["active_line"]["line_id"], "sample_line_1")
                self.assertTrue(response["active_line"]["translation"])
                self.assertTrue(
                    all(
                        line["translation"] == ""
                        for line in response["context_lines"]
                        if not line["is_active"]
                    )
                )

                live_response = _post_multipart_audio(
                    f"{base_url}/api/live-chunk",
                    audio_path.read_bytes(),
                    session_id="test-session",
                    fields={"within_shabad_id": "sample_shabad"},
                )
                self.assertEqual(live_response["status"], "identified")
                self.assertEqual(live_response["session_id"], "test-session")
                self.assertEqual(live_response["live"]["status"], "accepted")
                self.assertEqual(live_response["within_shabad_id"], "sample_shabad")
                self.assertEqual(live_response["latest_query"], "kahe re ban khojan jai")

                labeler_html = urlopen(f"{base_url}/labeler", timeout=5).read().decode("utf-8")
                self.assertIn("labelAudio", labeler_html)
                self.assertIn("recordingSelect", labeler_html)
                self.assertIn("rewindButton", labeler_html)
                self.assertIn("forwardButton", labeler_html)
                self.assertIn("scrubber", labeler_html)
                self.assertIn("previousShabadButton", labeler_html)
                self.assertIn("nextShabadButton", labeler_html)
                self.assertIn("captionTeacherPanel", labeler_html)

                mobile_html = urlopen(f"{base_url}/mobile-review", timeout=5).read().decode("utf-8")
                self.assertIn("mobileReviewAudio", mobile_html)
                self.assertNotIn("mobileClipAudio", mobile_html)
                self.assertIn('preload="none"', mobile_html)
                self.assertIn("mobileDiagnostics", mobile_html)
                self.assertIn("mobileReviewMode", mobile_html)
                self.assertIn("mobileAcceptButton", mobile_html)
                self.assertIn("mobileUndoButton", mobile_html)
                self.assertIn("mobileSelfTestButton", mobile_html)
                self.assertIn("mobileSelectedLineWords", mobile_html)
                self.assertIn("Caption Phrase", mobile_html)
                self.assertIn("Selected Line", mobile_html)
                self.assertIn("Full Shabad", mobile_html)
                mobile_js = urlopen(f"{base_url}/mobile-review.js", timeout=5).read().decode("utf-8")
                self.assertIn("/api/mobile-review-state", mobile_js)
                self.assertIn("/api/mobile-review-self-test", mobile_js)
                self.assertNotIn("mobileClipAudio", mobile_js)
                self.assertIn("/api/caption-review", mobile_js)
                self.assertIn("renderDiagnostics", mobile_js)
                self.assertIn("ensureAudioMetadata", mobile_js)
                self.assertIn("startUserActivatedPlayback", mobile_js)
                self.assertIn("applyPendingSeek", mobile_js)
                self.assertIn("syncProposalToAudioTime", mobile_js)
                self.assertIn("proposalIndexAtTime", mobile_js)
                self.assertIn("teacherWordRangeForLine", mobile_js)
                self.assertIn("rejectCurrentWordCitation", mobile_js)
                self.assertIn("word_reject", mobile_js)
                self.assertIn("ensureCurrentProposalShabadLoaded", mobile_js)
                self.assertIn("shabadLockedToUrl", mobile_js)
                self.assertIn("unreview", mobile_js)
                self.assertIn("Unreviewed", mobile_html)

                calibration_html = urlopen(
                    f"{base_url}/calibration-review",
                    timeout=5,
                ).read().decode("utf-8")
                self.assertIn("calibrationQueueSelect", calibration_html)
                self.assertIn("calibrationClassificationSelect", calibration_html)
                self.assertIn("calibrationAudio", calibration_html)
                self.assertIn("Gemini Audio", calibration_html)
                self.assertIn("Canonical Sanitizer", calibration_html)
                self.assertIn("YouTube Raw", calibration_html)
                calibration_js = urlopen(
                    f"{base_url}/calibration-review.js",
                    timeout=5,
                ).read().decode("utf-8")
                self.assertIn("/api/calibration-review-state", calibration_js)
                self.assertIn("classificationTone", calibration_js)

                calibration_state = json.loads(
                    urlopen(
                        f"{base_url}/api/calibration-review-state",
                        timeout=5,
                    ).read().decode("utf-8")
                )
                self.assertTrue(calibration_state["available"])
                self.assertEqual(calibration_state["run"]["run_id"], "iteration_002_fixture")
                self.assertEqual(calibration_state["selected"]["queue"], "human_review")
                self.assertEqual(calibration_state["page"]["total"], 3)
                self.assertEqual(calibration_state["page"]["eligible_total"], 5)
                self.assertEqual(calibration_state["page"]["excluded_short_total"], 1)
                self.assertEqual(
                    {queue["id"]: queue["count"] for queue in calibration_state["queues"]},
                    {
                        "human_review": 3,
                        "errors": 1,
                        "abstentions": 1,
                        "uncertain": 1,
                        "model_retry": 1,
                        "confirmed": 1,
                        "all": 5,
                    },
                )
                self.assertTrue(
                    all(window["audio_url"] for window in calibration_state["windows"])
                )

                error_windows = json.loads(
                    urlopen(
                        f"{base_url}/api/calibration-review-state?queue=errors",
                        timeout=5,
                    ).read().decode("utf-8")
                )
                self.assertEqual(error_windows["page"]["total"], 1)
                self.assertEqual(
                    error_windows["windows"][0]["classification"],
                    "candidate_conflict",
                )

                abstention_windows = json.loads(
                    urlopen(
                        f"{base_url}/api/calibration-review-state?queue=all&classification=sanitizer_abstains",
                        timeout=5,
                    ).read().decode("utf-8")
                )
                self.assertEqual(abstention_windows["page"]["total"], 1)
                self.assertEqual(
                    abstention_windows["windows"][0]["video_id"],
                    "fixture-video-b",
                )

                calibration_audio = urlopen(
                    f"{base_url}/api/calibration-window-audio?run_id=iteration_002_fixture&window_id=fixture-video-a:0030.000-0060.000",
                    timeout=5,
                ).read()
                self.assertEqual(calibration_audio, (calibration_root / "iteration_002_fixture" / "clip.wav").read_bytes())

                state = json.loads(
                    urlopen(
                        f"{base_url}/api/labeler-state?recording_id=recording-1",
                        timeout=5,
                    ).read().decode("utf-8")
                )
                self.assertEqual(state["recording"]["recording_id"], "recording-1")
                self.assertEqual(state["recordings"][0]["recording_id"], "recording-1")
                self.assertEqual(state["recordings"][0]["shabad_title"], "Sample Shabad")
                self.assertTrue(state["recordings"][0]["has_caption_teacher"])
                self.assertEqual(state["shabad"]["lines"][0]["line_id"], "sample_line_1")
                self.assertEqual(state["shabad"]["lines"][0]["text"], "ਕਾਹੇ ਰੇ ਬਨ ਖੋਜਨ ਜਾਈ ॥")
                self.assertEqual(
                    state["shabad"]["lines"][0]["word_units"],
                    ["ਕਾਹੇ", "ਰੇ", "ਬਨ", "ਖੋਜਨ", "ਜਾਈ"],
                )
                self.assertTrue(state["caption_teacher"]["available"])
                self.assertEqual(
                    state["caption_teacher"]["tokens"][0]["token_text"],
                    "ਕਾਹੇ",
                )
                self.assertEqual(
                    state["caption_teacher"]["proposals"][0]["candidate_line_id"],
                    "sample_line_1",
                )
                self.assertEqual(state["caption_teacher"]["dominant_shabad_id"], "sample_shabad")
                self.assertEqual(state["shabad_navigation"]["current_index"], 0)
                self.assertEqual(
                    state["shabad_navigation"]["next"]["shabad_id"],
                    "sample_shabad_2",
                )

                mobile_state = json.loads(
                    urlopen(
                        f"{base_url}/api/mobile-review-state?recording_id=recording-1",
                        timeout=5,
                    ).read().decode("utf-8")
                )
                self.assertEqual(mobile_state["recording"]["recording_id"], "recording-1")
                self.assertEqual(mobile_state["caption_teacher"]["tokens"], [])
                self.assertEqual(
                    mobile_state["caption_teacher"]["proposals"][0]["proposal_id"],
                    "fixture_video:match:000001",
                )
                self.assertEqual(
                    mobile_state["caption_teacher"]["proposal_page"]["review_mode"],
                    "unreviewed",
                )
                self.assertEqual(
                    mobile_state["caption_teacher"]["proposal_page"]["returned"],
                    26,
                )
                self.assertEqual(mobile_state["caption_teacher"]["review_counts"], {})

                second_mobile_page = json.loads(
                    urlopen(
                        f"{base_url}/api/mobile-review-state?recording_id=recording-1&proposal_limit=25&proposal_offset=25",
                        timeout=5,
                    ).read().decode("utf-8")
                )
                self.assertEqual(second_mobile_page["caption_teacher"]["proposal_page"]["review_mode"], "unreviewed")
                self.assertEqual(second_mobile_page["caption_teacher"]["proposal_page"]["offset"], 25)
                self.assertEqual(second_mobile_page["caption_teacher"]["proposal_page"]["returned"], 1)

                default_mobile_state = json.loads(
                    urlopen(
                        f"{base_url}/api/mobile-review-state",
                        timeout=5,
                    ).read().decode("utf-8")
                )
                self.assertEqual(default_mobile_state["recording"]["recording_id"], "sgpc-recording-1")
                self.assertEqual(default_mobile_state["recordings"][0]["recording_id"], "sgpc-recording-1")
                self.assertEqual(
                    default_mobile_state["recordings"][0]["source_collection"],
                    "sgpc_harmandir_sahib",
                )

                mobile_self_test = json.loads(
                    urlopen(
                        f"{base_url}/api/mobile-review-self-test",
                        timeout=5,
                    ).read().decode("utf-8")
                )
                self.assertTrue(mobile_self_test["ok"])
                self.assertEqual(mobile_self_test["recording"]["recording_id"], "sgpc-recording-1")
                self.assertEqual(
                    mobile_self_test["caption_teacher"]["source_collection"],
                    "sgpc_harmandir_sahib",
                )
                self.assertTrue(mobile_self_test["server"]["range_audio"])
                self.assertFalse(mobile_self_test["server"]["writes_review_log"])
                self.assertTrue(all(check["ok"] for check in mobile_self_test["checks"]))

                if shutil.which("ffmpeg"):
                    with urlopen(
                        f"{base_url}/api/proposal-audio?recording_id=recording-1&proposal_id=fixture_video:match:000001",
                        timeout=10,
                    ) as proposal_audio:
                        self.assertEqual(proposal_audio.status, 200)
                        self.assertEqual(proposal_audio.headers["Content-Type"], "audio/mpeg")
                        self.assertGreater(len(proposal_audio.read()), 0)

                reviewed = _post_json(
                    f"{base_url}/api/caption-review",
                    {
                        "recording_id": "recording-1",
                        "proposal_id": "fixture_video:match:000001",
                        "action": "accept",
                    },
                )
                self.assertEqual(reviewed["review_counts"], {"accept": 1})
                self.assertEqual(
                    reviewed["review_status_by_proposal"]["fixture_video:match:000001"]["action"],
                    "accept",
                )

                mobile_state_after_review = json.loads(
                    urlopen(
                        f"{base_url}/api/mobile-review-state?recording_id=recording-1",
                        timeout=5,
                    ).read().decode("utf-8")
                )
                self.assertEqual(
                    mobile_state_after_review["caption_teacher"]["review_counts"],
                    {"accept": 1},
                )
                self.assertEqual(
                    mobile_state_after_review["caption_teacher"]["proposal_page"]["unreviewed_total"],
                    25,
                )

                undone = _post_json(
                    f"{base_url}/api/caption-review",
                    {
                        "recording_id": "recording-1",
                        "proposal_id": "fixture_video:match:000001",
                        "action": "unreview",
                    },
                )
                self.assertEqual(undone["review_counts"], {})
                self.assertNotIn(
                    "fixture_video:match:000001",
                    undone["review_status_by_proposal"],
                )

                mobile_state_after_undo = json.loads(
                    urlopen(
                        f"{base_url}/api/mobile-review-state?recording_id=recording-1",
                        timeout=5,
                    ).read().decode("utf-8")
                )
                self.assertEqual(
                    mobile_state_after_undo["caption_teacher"]["proposal_page"]["unreviewed_total"],
                    26,
                )

                next_state = json.loads(
                    urlopen(
                        f"{base_url}/api/labeler-state?recording_id=recording-1&shabad_id=sample_shabad_2",
                        timeout=5,
                    ).read().decode("utf-8")
                )
                self.assertEqual(next_state["shabad"]["shabad_id"], "sample_shabad_2")
                self.assertEqual(next_state["shabad_navigation"]["current_index"], 1)
                self.assertEqual(
                    next_state["shabad_navigation"]["previous"]["shabad_id"],
                    "sample_shabad",
                )

                audio_response = urlopen(
                    f"{base_url}/api/recording-audio?recording_id=recording-1",
                    timeout=5,
                ).read()
                self.assertEqual(audio_response, audio_path.read_bytes())

                range_request = Request(
                    f"{base_url}/api/recording-audio?recording_id=recording-1",
                    headers={"Range": "bytes=0-5"},
                )
                with urlopen(range_request, timeout=5) as response:
                    self.assertEqual(response.status, 206)
                    self.assertEqual(
                        response.headers["Content-Range"],
                        f"bytes 0-5/{audio_path.stat().st_size}",
                    )
                    self.assertEqual(response.headers["Accept-Ranges"], "bytes")
                    self.assertEqual(response.read(), audio_path.read_bytes()[:6])

                search = json.loads(
                    urlopen(
                        f"{base_url}/api/search-lines?q=sarab+nivasi&top_k=5",
                        timeout=5,
                    ).read().decode("utf-8")
                )
                self.assertEqual(search["results"][0]["line_id"], "sample_line_2")
                self.assertEqual(search["results"][0]["shabad_id"], "sample_shabad")
                self.assertEqual(search["results"][0]["text"], "ਸਰਬ ਨਿਵਾਸੀ ਸਦਾ ਅਲੇਪਾ ॥")
                self.assertEqual(
                    search["results"][0]["word_units"],
                    ["ਸਰਬ", "ਨਿਵਾਸੀ", "ਸਦਾ", "ਅਲੇਪਾ"],
                )

                first_letter_search = json.loads(
                    urlopen(
                        f"{base_url}/api/search-lines?q=krbkj&top_k=5",
                        timeout=5,
                    ).read().decode("utf-8")
                )
                self.assertEqual(first_letter_search["results"][0]["line_id"], "sample_line_1")

                first_label = _post_json(
                    f"{base_url}/api/label-line-click",
                    {"recording_id": "recording-1", "line_id": "sample_line_1", "time_s": 1.25},
                )
                self.assertEqual(first_label["labels"][0]["start_s"], "1.25")
                self.assertEqual(first_label["labels"][0]["end_s"], "")
                self.assertEqual(first_label["labels"][0]["state"], "line")
                self.assertEqual(first_label["labels"][0]["text"], "ਕਾਹੇ ਰੇ ਬਨ ਖੋਜਨ ਜਾਈ ॥")

                second_label = _post_json(
                    f"{base_url}/api/label-line-click",
                    {
                        "recording_id": "recording-1",
                        "line_id": "sample_line_2",
                        "time_s": 4.0,
                        "state": "repeat",
                        "word_start_index": 0,
                        "word_end_index": 2,
                        "phrase_note": "repeat opening words",
                    },
                )
                self.assertEqual(second_label["labels"][0]["end_s"], "4")
                self.assertEqual(second_label["labels"][1]["line_id"], "sample_line_2")
                self.assertEqual(second_label["labels"][1]["state"], "repeat")
                self.assertEqual(second_label["labels"][1]["word_start_index"], "0")
                self.assertEqual(second_label["labels"][1]["word_end_index"], "2")
                self.assertEqual(second_label["labels"][1]["phrase_note"], "repeat opening words")

                replaced_label = _post_json(
                    f"{base_url}/api/label-line-click",
                    {
                        "recording_id": "recording-1",
                        "line_id": "sample_line_1",
                        "time_s": 4.5,
                        "word_start_index": 3,
                        "word_end_index": 4,
                        "phrase_note": "caption_teacher_review",
                        "replace_active": True,
                    },
                )
                self.assertEqual(len(replaced_label["labels"]), 2)
                self.assertEqual(replaced_label["labels"][1]["start_s"], "4")
                self.assertEqual(replaced_label["labels"][1]["end_s"], "")
                self.assertEqual(replaced_label["labels"][1]["line_id"], "sample_line_1")
                self.assertEqual(replaced_label["labels"][1]["word_start_index"], "3")
                self.assertEqual(replaced_label["labels"][1]["word_end_index"], "4")

                finished = _post_json(
                    f"{base_url}/api/label-finish",
                    {"recording_id": "recording-1", "time_s": 7.5},
                )
                self.assertEqual(finished["labels"][1]["end_s"], "7.5")

                reset = _post_json(
                    f"{base_url}/api/label-reset",
                    {"recording_id": "recording-1", "shabad_id": "sample_shabad_2"},
                )
                self.assertEqual(reset["labels"], [])
                self.assertEqual(reset["shabad"]["shabad_id"], "sample_shabad_2")

                upload_audio = _wav_bytes()
                uploaded = _post_multipart_audio(
                    f"{base_url}/api/recording-upload",
                    upload_audio,
                )
                self.assertEqual(uploaded["recording"]["shabad_id"], "")
                self.assertIsNone(uploaded["shabad"])
                self.assertEqual(uploaded["labels"], [])
            finally:
                server.shutdown()
                server.server_close()
                thread.join(timeout=5)


def _post_multipart_audio(
    url: str,
    audio_bytes: bytes,
    *,
    session_id: str | None = None,
    fields: dict[str, str] | None = None,
) -> dict:
    boundary = "----KhojiBoundary"
    parts = [
        f"--{boundary}\r\n".encode("utf-8"),
        b'Content-Disposition: form-data; name="translation_language"\r\n\r\n',
        b"Punjabi\r\n",
    ]
    if session_id is not None:
        parts.extend(
            [
                f"--{boundary}\r\n".encode("utf-8"),
                b'Content-Disposition: form-data; name="session_id"\r\n\r\n',
                session_id.encode("utf-8"),
                b"\r\n",
            ]
        )
    for name, value in (fields or {}).items():
        parts.extend(
            [
                f"--{boundary}\r\n".encode("utf-8"),
                f'Content-Disposition: form-data; name="{name}"\r\n\r\n'.encode("utf-8"),
                value.encode("utf-8"),
                b"\r\n",
            ]
        )
    parts.extend(
        [
            f"--{boundary}\r\n".encode("utf-8"),
            b'Content-Disposition: form-data; name="audio"; filename="clip.wav"\r\n',
            b"Content-Type: audio/wav\r\n\r\n",
            audio_bytes,
            b"\r\n",
            f"--{boundary}--\r\n".encode("utf-8"),
        ]
    )
    body = b"".join(parts)
    request = Request(
        url,
        data=body,
        method="POST",
        headers={"Content-Type": f"multipart/form-data; boundary={boundary}"},
    )
    return json.loads(urlopen(request, timeout=5).read().decode("utf-8"))


def _post_json(url: str, payload: dict) -> dict:
    request = Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        method="POST",
        headers={"Content-Type": "application/json"},
    )
    return json.loads(urlopen(request, timeout=5).read().decode("utf-8"))


def _write_manifest_fixture(directory: Path) -> tuple[Path, Path]:
    audio_path = directory / "clip.wav"
    audio_path.write_bytes(_wav_bytes())
    clip = BenchmarkClip(
        clip_id="clip-1",
        shabad_id="sample_shabad",
        line_id="sample_line_1",
        start_ms=0,
        end_ms=2000,
        audio_path=audio_path,
        split="dev",
        kind="paath",
        transcript="kahe re ban khojan jai",
        sha256=sha256_file(audio_path),
    )
    manifest_path = directory / "manifest.jsonl"
    manifest_path.write_text(
        json.dumps(clip.to_manifest_record(directory), ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    return manifest_path, audio_path


def _wav_bytes() -> bytes:
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as wav:
        wav.setnchannels(1)
        wav.setsampwidth(2)
        wav.setframerate(16000)
        wav.writeframes(b"\x00\x00" * 1600)
    return buffer.getvalue()


def _write_recording_manifest_fixture(directory: Path, audio_path: Path) -> Path:
    recording_dir = directory / "recordings"
    recording_dir.mkdir()
    teacher_dir = directory / "youtube_caption_teacher" / "fixture_video"
    teacher_dir.mkdir(parents=True)
    (teacher_dir / "caption_tokens.jsonl").write_text(
        json.dumps(
            {
                "token_id": "fixture_video:pa:000000",
                "video_id": "fixture_video",
                "language": "pa",
                "token_text": "ਕਾਹੇ",
                "normalized_text": "ਕਾਹੇ",
                "start_ms": 1000,
                "end_ms": 1200,
            },
            ensure_ascii=False,
        )
        + "\n",
        encoding="utf-8",
    )
    (teacher_dir / "canonical_alignment_proposals.jsonl").write_text(
        "\n".join(
            json.dumps(
                {
                    "proposal_id": f"fixture_video:match:{index:06d}",
                    "source_type": YOUTUBE_CAPTION_TEACHER_SOURCE,
                    "video_id": "fixture_video",
                    "caption_language": "pa",
                    "status": "matched",
                    "token_start_index": index - 1,
                    "token_end_index": index,
                    "token_start_ms": 1000 + index,
                    "token_end_ms": 1200 + index,
                    "source_token_ids": ["fixture_video:pa:000000"],
                    "raw_caption_words": ["ਕਾਹੇ"],
                    "normalized_caption_words": ["ਕਾਹੇ"],
                    "candidate_shabad_id": "sample_shabad",
                    "candidate_line_id": "sample_line_1",
                    "line_order": 1,
                    "word_start_index": 0,
                    "word_end_index": 1,
                    "confidence": 1.0,
                    "alignment_reason": "exact_word_window",
                    "canonical_words": ["ਕਾਹੇ"],
                },
                ensure_ascii=False,
            )
            for index in range(1, 27)
        )
        + "\n",
        encoding="utf-8",
    )
    (teacher_dir / "summary.json").write_text(
        json.dumps(
            {
                "video_id": "fixture_video",
                "dominant_shabad_id": "sample_shabad",
                "shabad_vote_counts": {"sample_shabad": 1},
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    sgpc_teacher_dir = directory / "youtube_caption_teacher" / "sgpc_fixture_video"
    sgpc_teacher_dir.mkdir(parents=True)
    (sgpc_teacher_dir / "caption_tokens.jsonl").write_text(
        json.dumps(
            {
                "token_id": "sgpc_fixture_video:pa:000000",
                "video_id": "sgpc_fixture_video",
                "language": "pa",
                "token_text": "ਸਰਬ",
                "normalized_text": "ਸਰਬ",
                "start_ms": 2000,
                "end_ms": 2200,
            },
            ensure_ascii=False,
        )
        + "\n",
        encoding="utf-8",
    )
    (sgpc_teacher_dir / "canonical_alignment_proposals.jsonl").write_text(
        json.dumps(
            {
                "proposal_id": "sgpc_fixture_video:match:000001",
                "source_type": YOUTUBE_CAPTION_TEACHER_SOURCE,
                "video_id": "sgpc_fixture_video",
                "caption_language": "pa",
                "status": "matched",
                "token_start_index": 0,
                "token_end_index": 1,
                "token_start_ms": 2000,
                "token_end_ms": 2200,
                "source_token_ids": ["sgpc_fixture_video:pa:000000"],
                "raw_caption_words": ["ਸਰਬ"],
                "normalized_caption_words": ["ਸਰਬ"],
                "candidate_shabad_id": "sample_shabad",
                "candidate_line_id": "sample_line_2",
                "line_order": 2,
                "word_start_index": 0,
                "word_end_index": 1,
                "confidence": 1.0,
                "alignment_reason": "exact_word_window",
                "canonical_words": ["ਸਰਬ"],
            },
            ensure_ascii=False,
        )
        + "\n",
        encoding="utf-8",
    )
    (sgpc_teacher_dir / "summary.json").write_text(
        json.dumps(
            {
                "video_id": "sgpc_fixture_video",
                "dominant_shabad_id": "sample_shabad",
                "shabad_vote_counts": {"sample_shabad": 1},
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    manifest_path = recording_dir / "manifest.jsonl"
    notes = {
        "source_type": YOUTUBE_CAPTION_TEACHER_SOURCE,
        "video_id": "fixture_video",
        "title": "Fixture video",
        "dominant_shabad_id": "sample_shabad",
        "inferred_shabad_id": "sample_shabad",
        "caption_teacher_dir": os.path.relpath(teacher_dir, recording_dir),
        "caption_tokens_path": os.path.relpath(teacher_dir / "caption_tokens.jsonl", recording_dir),
        "canonical_alignment_proposals_path": os.path.relpath(
            teacher_dir / "canonical_alignment_proposals.jsonl",
            recording_dir,
        ),
        "summary_path": os.path.relpath(teacher_dir / "summary.json", recording_dir),
    }
    record = {
        "recording_id": "recording-1",
        "shabad_id": "",
        "audio_path": os.path.relpath(audio_path, recording_dir),
        "duration_ms": 10000,
        "sha256": sha256_file(audio_path),
        "kind": "kirtan",
        "split": "dev",
        "has_vocals": True,
        "source": "fixture",
        "notes": json.dumps(notes, ensure_ascii=False, separators=(",", ":")),
        "line_labels_path": "",
    }
    sgpc_notes = {
        "source_type": YOUTUBE_CAPTION_TEACHER_SOURCE,
        "source_collection": "sgpc_harmandir_sahib",
        "content_kind": "kirtan",
        "source_decision": "accept",
        "video_id": "sgpc_fixture_video",
        "title": "Official SGPC LIVE | Gurbani Kirtan | Sachkhand Sri Harmandir Sahib",
        "dominant_shabad_id": "sample_shabad",
        "inferred_shabad_id": "sample_shabad",
        "caption_teacher_dir": os.path.relpath(sgpc_teacher_dir, recording_dir),
        "caption_tokens_path": os.path.relpath(sgpc_teacher_dir / "caption_tokens.jsonl", recording_dir),
        "canonical_alignment_proposals_path": os.path.relpath(
            sgpc_teacher_dir / "canonical_alignment_proposals.jsonl",
            recording_dir,
        ),
        "summary_path": os.path.relpath(sgpc_teacher_dir / "summary.json", recording_dir),
    }
    sgpc_record = {
        "recording_id": "sgpc-recording-1",
        "shabad_id": "",
        "audio_path": os.path.relpath(audio_path, recording_dir),
        "duration_ms": 10000,
        "sha256": sha256_file(audio_path),
        "kind": "kirtan",
        "split": "review",
        "has_vocals": True,
        "source": "youtube_auto_caption_teacher",
        "notes": json.dumps(sgpc_notes, ensure_ascii=False, separators=(",", ":")),
        "line_labels_path": "",
    }
    manifest_path.write_text(
        json.dumps(record, ensure_ascii=False) + "\n"
        + json.dumps(sgpc_record, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    return manifest_path


def _write_calibration_fixture(directory: Path) -> Path:
    calibration_root = directory / "sanitizer_refinement"
    run_dir = calibration_root / "iteration_002_fixture"
    run_dir.mkdir(parents=True)
    (run_dir / "clip.wav").write_bytes(_wav_bytes())

    def row(
        *,
        window_id: str,
        video_id: str,
        start_seconds: float,
        end_seconds: float,
        classification: str,
    ) -> dict:
        return {
            "window_id": window_id,
            "video_id": video_id,
            "start_seconds": start_seconds,
            "end_seconds": end_seconds,
            "duration_seconds": end_seconds - start_seconds,
            "clip_path": "clip.wav",
            "model_ok": classification != "model_failure",
            "model_confidence": 0.9,
            "model_has_intelligible_voice": True,
            "model_finish_reason": "STOP",
            "model_error": "",
            "model_heard_gurmukhi_words": "ਕਾਹੇ ਰੇ ਬਨ ਖੋਜਨ ਜਾਈ",
            "model_word_count": 5,
            "raw_caption_words": "ਕਾਹੇ ਰੇ ਬਨ ਖੋਜਨ ਜਾਈ",
            "raw_caption_word_count": 5,
            "canonical_sanitizer_words": "ਕਾਹੇ ਰੇ ਬਨ ਖੋਜਨ ਜਾਈ",
            "canonical_sanitizer_word_count": 5,
            "proposal_count": 5,
            "review_tier_counts": {"training_safe": 5},
            "unresolved_share": 0.0,
            "sanitizer_shabad_id": "sample_shabad",
            "sanitizer_candidate_counts": {"sample_shabad": 5},
            "model_corpus_shabad_id": "sample_shabad",
            "model_corpus_vote_ratio": 2.5,
            "model_corpus_decisive": True,
            "raw_agreement": {"model_coverage": 1.0, "source_coverage": 1.0, "f1": 1.0},
            "canonical_agreement": {"model_coverage": 1.0, "source_coverage": 1.0, "f1": 1.0},
            "raw_loose_character_agreement": {"model_coverage": 1.0},
            "canonical_loose_character_agreement": {"model_coverage": 1.0},
            "classification": classification,
        }

    rows = [
        row(
            window_id="fixture-video-a:0000.000-0030.000",
            video_id="fixture-video-a",
            start_seconds=0,
            end_seconds=30,
            classification="sanitizer_agrees",
        ),
        row(
            window_id="fixture-video-a:0030.000-0060.000",
            video_id="fixture-video-a",
            start_seconds=30,
            end_seconds=60,
            classification="candidate_conflict",
        ),
        row(
            window_id="fixture-video-b:0000.000-0030.000",
            video_id="fixture-video-b",
            start_seconds=0,
            end_seconds=30,
            classification="sanitizer_abstains",
        ),
        row(
            window_id="fixture-video-b:0030.000-0060.000",
            video_id="fixture-video-b",
            start_seconds=30,
            end_seconds=60,
            classification="model_failure",
        ),
        row(
            window_id="fixture-video-a:0060.000-0090.000",
            video_id="fixture-video-a",
            start_seconds=60,
            end_seconds=90,
            classification="partial_agreement",
        ),
        row(
            window_id="fixture-video-a:0090.000-0090.050",
            video_id="fixture-video-a",
            start_seconds=90,
            end_seconds=90.05,
            classification="low_agreement",
        ),
    ]
    (run_dir / "calibration_report.jsonl").write_text(
        "\n".join(json.dumps(item, ensure_ascii=False) for item in rows) + "\n",
        encoding="utf-8",
    )
    (run_dir / "calibration_summary.json").write_text(
        json.dumps(
            {
                "window_count": 6,
                "eligible_window_count": 5,
                "excluded_short_window_count": 1,
                "timing_padding_seconds": 2.0,
            }
        ) + "\n",
        encoding="utf-8",
    )
    return calibration_root


def _write_corpus_fixture(directory: Path) -> Path:
    corpus_path = directory / "corpus.jsonl"
    records = [
        {
            "shabad_id": "sample_shabad",
            "title": "Sample Shabad",
            "ang": 684,
            "raag": "Dhanasri",
            "author": "Fixture",
            "lines": [
                {
                    "line_id": "sample_line_1",
                    "order": 1,
                    "gurmukhi": "ਕਾਹੇ ਰੇ ਬਨ ਖੋਜਨ ਜਾਈ ॥",
                    "transliteration": "kahe re ban khojan jai",
                    "metadata": {
                        "translations": [
                            {
                                "source": "Fixture",
                                "language": "Punjabi",
                                "text": "ਹੇ ਭਾਈ! ਜੰਗਲ ਵਿਚ ਕਿਉਂ ਲੱਭਣ ਜਾਂਦਾ ਹੈਂ?",
                            }
                        ]
                    },
                },
                {
                    "line_id": "sample_line_2",
                    "order": 2,
                    "gurmukhi": "ਸਰਬ ਨਿਵਾਸੀ ਸਦਾ ਅਲੇਪਾ ॥",
                    "transliteration": "sarab nivasi sada alepa",
                },
            ],
        },
        {
            "shabad_id": "sample_shabad_2",
            "title": "Next Sample Shabad",
            "ang": 685,
            "raag": "Dhanasri",
            "author": "Fixture",
            "lines": [
                {
                    "line_id": "sample_line_3",
                    "order": 1,
                    "gurmukhi": "ਦੂਜਾ ਸਬਦ ॥",
                    "transliteration": "dooja sabad",
                }
            ],
        },
    ]
    corpus_path.write_text(
        "".join(json.dumps(record, ensure_ascii=False) + "\n" for record in records),
        encoding="utf-8",
    )
    return corpus_path


if __name__ == "__main__":
    unittest.main()
