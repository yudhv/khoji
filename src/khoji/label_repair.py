"""Conservative, replayable label proposals from cached acoustic evidence.

This is not a transcriber or a forced aligner. Caption offsets remain estimates;
neither text agreement nor an old teacher confidence can certify audio timing.
"""
from __future__ import annotations

from collections import Counter, defaultdict
from dataclasses import dataclass
from typing import Iterable

from .gurmukhi_units import normalize_model_gurmukhi, tokenize_word_units


REPAIR_VERSION = "cached-phrase-v2-spacing"
MIN_ANCHOR_WORDS = 3


def word_key(word: str) -> str:
    # Only historical final short vowels are relaxed. Keep internal/long vowels,
    # aspiration and nasal marks, unlike the older loose character matcher.
    word = normalize_model_gurmukhi(word)
    return word[:-1] if len(word) > 2 and word.endswith(("ਿ", "ੁ")) else word


@dataclass(frozen=True)
class CanonicalLine:
    line_id: str
    shabad_id: str
    line_order: int
    gurmukhi: str
    words: tuple[str, ...]
    keys: tuple[str, ...]

    @classmethod
    def from_mapping(cls, row: dict) -> "CanonicalLine":
        text = row.get("normalized_gurmukhi") or row["gurmukhi"]
        words = tuple(tokenize_word_units(text))
        return cls(row["line_id"], row["shabad_id"], int(row["line_order"]),
                   row.get("gurmukhi") or text, words, tuple(map(word_key, words)))

    def to_dict(self) -> dict:
        return {"line_id": self.line_id, "shabad_id": self.shabad_id,
                "line_order": self.line_order, "gurmukhi": self.gurmukhi}


class PhraseIndex:
    """Spacing-tolerant anchors with at least three distinct canonical words.

    Optional short vowels exist only at known canonical word boundaries. Source
    tokens remain intact: joining text for lookup never invents word timestamps.
    """

    def __init__(self, records: Iterable[dict]):
        self.lines = {}
        self.by_shabad = defaultdict(list)
        self.prefixes = defaultdict(set)
        self.variants = {}
        self.anchor_cache = {}
        for row in records:
            line = CanonicalLine.from_mapping(row)
            if line.line_id in self.lines:
                raise ValueError(f"Duplicate canonical ID: {line.line_id}")
            self.lines[line.line_id] = line
            self.by_shabad[line.shabad_id].append(line)
            variants = [tuple(sorted({word, key})) for word, key in zip(line.words, line.keys)]
            self.variants[line.line_id] = variants
            for i in range(len(line.keys) - 2):
                prefixes = {""}
                for options in variants[i:i + 3]:
                    prefixes = {(prefix + option)[:6] for prefix in prefixes for option in options}
                for prefix in prefixes:
                    self.prefixes[len(prefix), prefix].add((line.line_id, i))
        for lines in self.by_shabad.values():
            lines.sort(key=lambda line: (line.line_order, line.line_id))

    def matches(self, keys: tuple[str, ...]) -> list[tuple[str, int, int, int]]:
        """Return (line ID, canonical start/end, source token end) at source start."""
        flat = "".join(keys)
        ends, offset = {}, 0
        for i, key in enumerate(keys):
            offset += len(key)
            ends[offset] = i + 1
        starts = set()
        for length in range(1, min(6, len(flat)) + 1):
            starts.update(self.prefixes.get((length, flat[:length]), ()))
        result = []
        for line_id, start in sorted(starts):
            offsets, distinct = {0}, set()
            for end in range(start, len(self.lines[line_id].words)):
                distinct.add(self.lines[line_id].keys[end])
                offsets = {pos + len(v) for pos in offsets for v in self.variants[line_id][end]
                           if flat.startswith(v, pos)}
                if not offsets:
                    break
                if len(distinct) >= MIN_ANCHOR_WORDS:
                    result.extend((line_id, start, end + 1, ends[pos]) for pos in sorted(offsets) if pos in ends)
        return result

    def evidence_ranges(self, line_id: str, start: int, end: int, keys: tuple[str, ...]) -> list[list[int]]:
        flat, boundaries = "".join(keys), [0]
        for key in keys:
            boundaries.append(boundaries[-1] + len(key))
        ends = {pos: i for i, pos in enumerate(boundaries)}
        found = set()
        for i, offset in enumerate(boundaries[:-1]):
            offsets = {offset}
            for options in self.variants[line_id][start:end]:
                offsets = {pos + len(v) for pos in offsets for v in options if flat.startswith(v, pos)}
                if not offsets:
                    break
            found.update((i, ends[pos]) for pos in offsets if pos in ends)
        return [list(pair) for pair in sorted(found)]

    def anchors(self, text: str) -> set[str]:
        if text in self.anchor_cache:
            return self.anchor_cache[text]
        keys = tuple(map(word_key, tokenize_word_units(text)))
        votes = Counter()
        phrases = defaultdict(set)
        for i in range(len(keys)):
            for line_id, start, end, _ in self.matches(keys[i:]):
                phrases[self.lines[line_id].keys[start:end]].add(line_id)
        for ids in phrases.values():
            shabads = {self.lines[line_id].shabad_id for line_id in ids}
            if len(shabads) == 1:
                votes.update(shabads)
        top = max(votes.values(), default=0)
        result = {shabad for shabad, count in votes.items() if count == top}
        self.anchor_cache[text] = result
        return result


def context_shabad(neighbors: list[dict], index: PhraseIndex) -> str | None:
    """Context may break a tie only with two corroborated neighboring windows."""
    votes = Counter()
    seen = set()
    for row in neighbors:
        if row["window_id"] in seen:
            continue
        seen.add(row["window_id"])
        if not row.get("model_ok") or not row.get("model_has_intelligible_voice"):
            continue
        caption = index.anchors(row.get("raw_caption_words", ""))
        teacher = index.anchors(row.get("model_heard_gurmukhi_words", ""))
        if len(caption) == 1 and caption == teacher:
            votes.update(caption)
    # Competing neighboring shabads signal a possible transition, not a majority.
    if len(votes) == 1 and next(iter(votes.values())) >= 2:
        return next(iter(votes))
    return None


def shared_phrases(tokens: list[dict], teacher_text: str, index: PhraseIndex) -> list[dict]:
    """Retain only contiguous phrases observed in BOTH evidence streams."""
    keys = tuple(word_key(t["normalized_text"]) for t in tokens)
    heard = tuple(map(word_key, tokenize_word_units(teacher_text)))
    results, teacher_cache = [], {}
    start = 0
    while start < len(keys):
        limit = start + 1
        while limit < len(keys) and _continuous(tokens[limit - 1:limit + 1]):
            limit += 1
        matches = index.matches(keys[start:limit])
        best_end, ranges, teacher_ranges = 0, defaultdict(set), set()
        for line_id, word_start, word_end, source_end in sorted(matches, key=lambda m: -m[3]):
            if source_end < best_end:
                break
            cache_key = (line_id, word_start, word_end)
            if cache_key not in teacher_cache:
                teacher_cache[cache_key] = index.evidence_ranges(*cache_key, heard)
            support = teacher_cache[cache_key]
            if not support:
                continue
            best_end = source_end
            ranges[line_id].add((word_start, word_end))
            teacher_ranges.update(map(tuple, support))
        if best_end:
            results.append({"start": start, "end": start + best_end, "line_ids": sorted(ranges),
                            "canonical_word_ranges": {lid: [list(r) for r in sorted(rs)] for lid, rs in ranges.items()},
                            "teacher_word_ranges": [list(r) for r in sorted(teacher_ranges)]})
            start += best_end
        else:
            start += 1
    return results


def _continuous(tokens: list[dict]) -> bool:
    return all(0 <= right["start_ms"] - left["end_ms"] <= 2500
               for left, right in zip(tokens, tokens[1:]))


def repair_window(packet: dict, row: dict, tokens: list[dict], index: PhraseIndex,
                  *, neighbors: list[dict] | None = None) -> dict:
    start_ms, end_ms = round(packet["start_seconds"] * 1000), round(packet["end_seconds"] * 1000)
    # Never claim a shared word from outside the actual teacher's audio window.
    tokens = [t for t in tokens if t["start_ms"] >= start_ms and t["end_ms"] <= end_ms
              and t["end_ms"] > t["start_ms"]]
    tokens.sort(key=lambda t: (t["start_ms"], t["token_index"]))
    reasons = []
    teacher = row.get("model_heard_gurmukhi_words") or ""
    if not row.get("audio_judged"):
        reasons.append("no_cached_audio_teacher")
    elif not row.get("model_ok"):
        reasons.append("cached_audio_teacher_failed")
    elif not row.get("model_has_intelligible_voice") or not teacher.strip():
        reasons.append("teacher_reports_no_lexical_audio_unverified")
    context = context_shabad(neighbors or [], index)
    phrases = [] if reasons else shared_phrases(tokens, teacher, index)
    segments = []
    for phrase in phrases:
        selected = tokens[phrase["start"]:phrase["end"]]
        all_ids = phrase["line_ids"]
        ids = all_ids
        used_context = False
        if len(ids) > 1 and context:
            contextual = [line_id for line_id in ids if index.lines[line_id].shabad_id == context]
            if contextual:
                ids, used_context = contextual, True
        sggs_ids = [line_id for line_id in ids if index.lines[line_id].shabad_id.startswith("SGGS:")]
        if not sggs_ids:
            status = "outside_sggs"
        elif len(sggs_ids) != len(ids):
            status = "ambiguous_source"
        elif len(ids) == 1:
            status = "proposed_line"
        elif len({index.lines[i].words for i in ids}) == 1:
            status = "text_equivalent_ids"
        else:
            status = "ambiguous_line"
        before = sorted({p["candidate_line_id"] for p in packet["current_proposals"]
                         if p.get("candidate_line_id")
                         and p["token_start_ms"] < selected[-1]["end_ms"]
                         and p["token_end_ms"] > selected[0]["start_ms"]})
        candidates = []
        for line_id in ids:
            line = index.lines[line_id]
            ranges = phrase["canonical_word_ranges"][line_id]
            candidates.append({**line.to_dict(),
                               "word_ranges": ranges,
                               "supported_phrase": " ".join(line.words[ranges[0][0]:ranges[0][1]])})
        segments.append({
            "segment_id": f"{packet['window_id']}:{selected[0]['token_id']}:{selected[-1]['token_id']}",
            "start_ms": selected[0]["start_ms"], "end_ms": selected[-1]["end_ms"],
            "relative_start_seconds": (selected[0]["start_ms"] - start_ms) / 1000,
            "relative_end_seconds": (selected[-1]["end_ms"] - start_ms) / 1000,
            "caption_text": " ".join(t["token_text"] for t in selected),
            "teacher_word_ranges": phrase["teacher_word_ranges"],
            "caption_token_ids": [t["token_id"] for t in selected],
            "candidate_line_ids": ids, "global_candidate_line_ids": all_ids,
            "candidates": candidates, "previous_line_ids": before,
            "assignment_changed": sorted(ids) != before,
            "context_shabad_id": context if used_context else None,
            "status": status, "line_identity_tier": "cached_audio_caption_agreement",
            "timing_status": "caption_estimate_not_acoustically_aligned",
            "caption_contains_interpolated_times": any(t.get("interpolated", True) for t in selected),
            "eligible_for_training": False, "eligible_for_gold_eval": False,
        })
    if not segments and not reasons:
        reasons.append("no_shared_distinctive_three_word_phrase")
    proposed = [s for s in segments if s["status"] in {"proposed_line", "text_equivalent_ids"}]
    if not proposed and segments:
        reasons.append("only_ambiguous_or_out_of_scope_phrases")
    covered = sum(s["end_ms"] - s["start_ms"] for s in proposed)
    shabads = sorted({c["shabad_id"] for s in segments for c in s["candidates"]})
    return {
        "window_id": packet["window_id"], "video_id": packet["video_id"],
        "start_seconds": packet["start_seconds"], "end_seconds": packet["end_seconds"],
        "clip_path": packet["clip_path"], "audio_sha256": packet["audio_sha256"],
        "legacy_decision": packet["legacy_decision"],
        "raw_caption_gurmukhi": " ".join(t["token_text"] for t in tokens),
        "cached_teacher_gurmukhi": teacher,
        "previous_sanitized_gurmukhi": packet["prior_sanitized_gurmukhi"],
        "status": "has_proposals" if proposed else "quarantined",
        "reasons": reasons, "segments": segments,
        "proposed_caption_seconds": round(covered / 1000, 3),
        "unassigned_seconds": round((end_ms - start_ms - covered) / 1000, 3),
        "full_shabads": {s: [line.to_dict() for line in index.by_shabad[s]] for s in shabads},
        "eligible_for_training": False, "eligible_for_gold_eval": False,
        "audio_verified_by_this_run": False,
    }
