---
name: Correct Weak Gurbani Alignments
description: Scan, slice, and correct weak or unresolved Gurbani audio alignment labels using context-aware spelling-insensitive matching and the human labeling web app.
---

# Correct Weak Gurbani Alignments Skill

Use this skill when the user wants to "improve alignment dataset quality", "correct weak alignments", "audit the caption-teacher proposals", or "resolve low-confidence labels" in Phase 1.

## Workflow

### 1. Identify Weak / Low-Confidence Alignments
Scan the ingested data folder for a video (e.g. `data/phase1/youtube_caption_teacher/<video_id>/`):
- Scan `caption_phrase_proposals.v4.jsonl` for proposals with a confidence score of less than `75%`, or entries marked with `"review_tier": "review_only"`.
- Group these weak spots by contiguous timestamp ranges.

### 2. Spelling-Insensitive Alignment Resolution
- The standardizer uses a loose Gurmukhi key index (`by_loose_word` and `_loose_gurmukhi_key` with initial vowel carriers mapped) to vote for candidate lines.
- It scores candidates using sub-span character sequence matcher and loose-word similarity scores.
- This ensures spelling variations (e.g. `"ਇਕ ਗੁਣ ਨਾਹੀ"` vs `"ਏਕੁ ਗੁਣੁ ਨਾਹੀ"`) are automatically and correctly aligned with high confidence.

### 3. Human Labeling App Fallback
- For any remaining low-confidence or unresolved segments where spelling matching fails (e.g., due to heavily corrupted transcription or music noise):
- Launch the human labeling web server:
  ```bash
  PYTHONPATH=src python3 -m khoji serve \
    --corpus data/shabados/sggs.jsonl \
    --recordings data/phase1/recordings/manifest.jsonl
  ```
- Guide the user to open `http://127.0.0.1:8765/labeler?recording_id=<video_id>` or `http://127.0.0.1:8765/mobile-review` in their browser.
- The user can play the audio and manually click the correct lines or adjust timestamps to perfect the alignment labels.
