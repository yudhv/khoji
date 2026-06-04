from __future__ import annotations

from collections import Counter
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import asdict, dataclass, is_dataclass
from typing import Any


REPORT_SCHEMA = "khoji.canonical_retrieval_report.v1"
SEEN_LINE_HELD_OUT_VIDEO_TRACK = "seen_line_held_out_video"
UNSEEN_LINE_ZERO_SHOT_FULL_CORPUS_TRACK = "unseen_line_zero_shot_full_corpus"

TRACK_LABELS = {
    SEEN_LINE_HELD_OUT_VIDEO_TRACK: "Seen-line held-out-video",
    UNSEEN_LINE_ZERO_SHOT_FULL_CORPUS_TRACK: "Unseen-line / zero-shot full-corpus",
}

_TRACK_ALIASES = {
    "seen": SEEN_LINE_HELD_OUT_VIDEO_TRACK,
    "seen_line": SEEN_LINE_HELD_OUT_VIDEO_TRACK,
    "seen_line_held_out_video": SEEN_LINE_HELD_OUT_VIDEO_TRACK,
    "seen_label_in_train": SEEN_LINE_HELD_OUT_VIDEO_TRACK,
    "held_out_seen_line": SEEN_LINE_HELD_OUT_VIDEO_TRACK,
    "unseen": UNSEEN_LINE_ZERO_SHOT_FULL_CORPUS_TRACK,
    "unseen_line": UNSEEN_LINE_ZERO_SHOT_FULL_CORPUS_TRACK,
    "zero_shot": UNSEEN_LINE_ZERO_SHOT_FULL_CORPUS_TRACK,
    "zero_shot_full_corpus": UNSEEN_LINE_ZERO_SHOT_FULL_CORPUS_TRACK,
    "unseen_line_zero_shot": UNSEEN_LINE_ZERO_SHOT_FULL_CORPUS_TRACK,
    "unseen_line_zero_shot_full_corpus": UNSEEN_LINE_ZERO_SHOT_FULL_CORPUS_TRACK,
}


@dataclass(frozen=True)
class RetrievalCandidate:
    line_id: str | None = None
    shabad_id: str | None = None
    score: float | None = None


@dataclass
class _TrackAccumulator:
    key: str
    label: str
    input_examples: int = 0
    evaluated_examples: int = 0
    with_predictions: int = 0
    excluded_examples: int = 0
    exclusions: Counter[str] | None = None
    line_hits: Counter[int] | None = None
    shabad_hits: Counter[int] | None = None
    false_confidence_count: int = 0

    def __post_init__(self) -> None:
        if self.exclusions is None:
            self.exclusions = Counter()
        if self.line_hits is None:
            self.line_hits = Counter()
        if self.shabad_hits is None:
            self.shabad_hits = Counter()


def build_canonical_retrieval_report(
    records: Iterable[Mapping[str, Any] | object],
    *,
    top_ks: Sequence[int] = (1, 3, 5),
    false_confidence_threshold: float = 0.8,
) -> dict[str, Any]:
    """Build a JSON-serializable canonical retrieval evaluation report.

    Records are intentionally simple mappings or dataclass-like objects. Each
    included record needs a gold line, a gold shabad, an evaluation track, and
    optional ranked predictions. Empty predictions are evaluated as misses so
    retrieval coverage remains visible.
    """

    normalized_top_ks = _normalize_top_ks(top_ks)
    threshold = float(false_confidence_threshold)
    tracks = {
        key: _TrackAccumulator(key=key, label=label)
        for key, label in TRACK_LABELS.items()
    }
    overall = _TrackAccumulator(key="overall", label="Overall")
    evaluated_rows: list[dict[str, Any]] = []
    excluded_rows: list[dict[str, Any]] = []

    for index, record in enumerate(records, 1):
        data = _as_mapping(record)
        example_id = _example_id(data, index)
        track_key = _track_key(data)
        track = tracks.get(track_key) if track_key else None

        overall.input_examples += 1
        if track is not None:
            track.input_examples += 1

        explicit_exclusion = _explicit_exclusion_reason(data)
        if explicit_exclusion is not None:
            _add_exclusion(
                overall,
                track,
                example_id=example_id,
                track_key=track_key,
                reason=explicit_exclusion,
                excluded_rows=excluded_rows,
            )
            continue

        if track is None:
            _add_exclusion(
                overall,
                None,
                example_id=example_id,
                track_key=None,
                reason="missing_evaluation_track",
                excluded_rows=excluded_rows,
            )
            continue

        gold_line_id = _gold_line_id(data)
        gold_shabad_id = _gold_shabad_id(data)
        if gold_line_id is None:
            _add_exclusion(
                overall,
                track,
                example_id=example_id,
                track_key=track_key,
                reason="missing_gold_line_id",
                excluded_rows=excluded_rows,
            )
            continue
        if gold_shabad_id is None:
            _add_exclusion(
                overall,
                track,
                example_id=example_id,
                track_key=track_key,
                reason="missing_gold_shabad_id",
                excluded_rows=excluded_rows,
            )
            continue

        line_candidates = _line_candidates(data)
        shabad_candidates = _shabad_candidates(data, line_candidates)
        max_k = max(normalized_top_ks)
        line_ids = [candidate.line_id for candidate in line_candidates if candidate.line_id]
        shabad_ids = [
            candidate.shabad_id for candidate in shabad_candidates if candidate.shabad_id
        ]
        top1 = line_candidates[0] if line_candidates else None
        top1_line_id = top1.line_id if top1 else None
        top1_score = top1.score if top1 else None

        track.evaluated_examples += 1
        overall.evaluated_examples += 1
        if line_candidates:
            track.with_predictions += 1
            overall.with_predictions += 1

        row_line_hits: dict[str, bool] = {}
        row_shabad_hits: dict[str, bool] = {}
        for k in normalized_top_ks:
            line_hit = gold_line_id in line_ids[:k]
            shabad_hit = gold_shabad_id in shabad_ids[:k]
            row_line_hits[f"top_{k}"] = line_hit
            row_shabad_hits[f"top_{k}"] = shabad_hit
            if line_hit:
                track.line_hits[k] += 1
                overall.line_hits[k] += 1
            if shabad_hit:
                track.shabad_hits[k] += 1
                overall.shabad_hits[k] += 1

        false_confident = (
            top1_line_id is not None
            and top1_score is not None
            and top1_line_id != gold_line_id
            and top1_score >= threshold
        )
        if false_confident:
            track.false_confidence_count += 1
            overall.false_confidence_count += 1

        evaluated_rows.append(
            {
                "example_id": example_id,
                "track": track_key,
                "gold_line_id": gold_line_id,
                "gold_shabad_id": gold_shabad_id,
                "top_line_ids": line_ids[:max_k],
                "top_shabad_ids": shabad_ids[:max_k],
                "top1_line_id": top1_line_id,
                "top1_score": top1_score,
                "line_hits": row_line_hits,
                "shabad_hits": row_shabad_hits,
                "false_confident": false_confident,
            }
        )

    return {
        "schema": REPORT_SCHEMA,
        "config": {
            "top_ks": list(normalized_top_ks),
            "false_confidence_threshold": threshold,
        },
        "overall": _summary(overall, normalized_top_ks, threshold),
        "tracks": {
            key: _summary(accumulator, normalized_top_ks, threshold)
            for key, accumulator in tracks.items()
        },
        "examples": evaluated_rows,
        "excluded_examples": excluded_rows,
    }


def render_canonical_retrieval_markdown(report: Mapping[str, Any]) -> str:
    """Render a canonical retrieval report dict as Markdown."""

    config = report.get("config", {})
    top_ks = [int(k) for k in config.get("top_ks", (1, 3, 5))]
    threshold = float(config.get("false_confidence_threshold", 0.8))
    rows = [report.get("overall", {})]
    tracks = report.get("tracks", {})
    if isinstance(tracks, Mapping):
        rows.extend(
            tracks.get(track_key, {})
            for track_key in (
                SEEN_LINE_HELD_OUT_VIDEO_TRACK,
                UNSEEN_LINE_ZERO_SHOT_FULL_CORPUS_TRACK,
            )
        )

    header = [
        "Track",
        "Input",
        "Evaluated",
        "Excluded",
        "Prediction coverage",
    ]
    header.extend(f"Line top-{k}" for k in top_ks)
    header.extend(f"Shabad top-{k}" for k in top_ks)
    header.append("False confidence")

    lines = [
        "# Canonical Retrieval Evaluation",
        "",
        f"Top-k: {', '.join(str(k) for k in top_ks)}",
        f"False-confidence threshold: {_format_float(threshold)}",
        "",
        _markdown_row(header),
        _markdown_row(["---"] * len(header)),
    ]
    for row in rows:
        if not isinstance(row, Mapping):
            continue
        lines.append(_markdown_row(_summary_markdown_cells(row, top_ks)))

    lines.extend(["", "## Exclusions", ""])
    exclusion_rows = _exclusion_rows(report)
    if not exclusion_rows:
        lines.append("No excluded examples.")
    else:
        lines.append(_markdown_row(["Scope", "Reason", "Count"]))
        lines.append(_markdown_row(["---", "---", "---"]))
        for scope, reason, count in exclusion_rows:
            lines.append(_markdown_row([scope, reason, str(count)]))

    return "\n".join(lines) + "\n"


def _normalize_top_ks(top_ks: Sequence[int]) -> tuple[int, ...]:
    normalized = sorted({int(k) for k in top_ks})
    if not normalized:
        raise ValueError("top_ks must contain at least one value")
    if any(k <= 0 for k in normalized):
        raise ValueError("top_ks values must be positive integers")
    return tuple(normalized)


def _summary(
    accumulator: _TrackAccumulator,
    top_ks: Sequence[int],
    threshold: float,
) -> dict[str, Any]:
    assert accumulator.exclusions is not None
    assert accumulator.line_hits is not None
    assert accumulator.shabad_hits is not None
    evaluated = accumulator.evaluated_examples
    without_predictions = evaluated - accumulator.with_predictions
    return {
        "key": accumulator.key,
        "label": accumulator.label,
        "coverage": {
            "input_examples": accumulator.input_examples,
            "evaluated_examples": evaluated,
            "excluded_examples": accumulator.excluded_examples,
            "with_predictions": accumulator.with_predictions,
            "without_predictions": without_predictions,
            "prediction_coverage": _rate(accumulator.with_predictions, evaluated),
            "evaluation_coverage": _rate(evaluated, accumulator.input_examples),
        },
        "exclusions": dict(sorted(accumulator.exclusions.items())),
        "line_top_k_accuracy": {
            f"top_{k}": _metric(accumulator.line_hits[k], evaluated) for k in top_ks
        },
        "shabad_top_k_accuracy": {
            f"top_{k}": _metric(accumulator.shabad_hits[k], evaluated) for k in top_ks
        },
        "false_confidence": {
            "threshold": threshold,
            "wrong_confident_top1": accumulator.false_confidence_count,
            "evaluated_examples": evaluated,
            "rate": _rate(accumulator.false_confidence_count, evaluated),
        },
    }


def _metric(correct: int, total: int) -> dict[str, Any]:
    return {"correct": correct, "total": total, "accuracy": _rate(correct, total)}


def _rate(numerator: int, denominator: int) -> float:
    return numerator / denominator if denominator else 0.0


def _as_mapping(record: Mapping[str, Any] | object) -> Mapping[str, Any]:
    if isinstance(record, Mapping):
        return record
    if is_dataclass(record):
        return asdict(record)
    raise TypeError("canonical retrieval records must be mappings or dataclass instances")


def _example_id(data: Mapping[str, Any], index: int) -> str:
    return _string_value(
        _first_value(data, ("example_id", "clip_id", "recording_id", "id"))
    ) or f"example-{index}"


def _track_key(data: Mapping[str, Any]) -> str | None:
    value = _first_value(data, ("evaluation_track", "track", "result_track", "group"))
    if value is not None:
        normalized = _normalize_track_name(str(value))
        if normalized in TRACK_LABELS:
            return normalized
        if normalized in _TRACK_ALIASES:
            return _TRACK_ALIASES[normalized]

    for key in (
        "line_seen_in_train",
        "seen_line",
        "gold_line_seen_in_train",
        "is_seen_line",
    ):
        if key in data:
            return (
                SEEN_LINE_HELD_OUT_VIDEO_TRACK
                if _bool_value(data[key])
                else UNSEEN_LINE_ZERO_SHOT_FULL_CORPUS_TRACK
            )

    for key in ("zero_shot", "is_zero_shot", "unseen_line"):
        if key in data:
            return (
                UNSEEN_LINE_ZERO_SHOT_FULL_CORPUS_TRACK
                if _bool_value(data[key])
                else SEEN_LINE_HELD_OUT_VIDEO_TRACK
            )

    return None


def _normalize_track_name(value: str) -> str:
    normalized = value.strip().lower()
    for character in (" ", "-", "/", "."):
        normalized = normalized.replace(character, "_")
    while "__" in normalized:
        normalized = normalized.replace("__", "_")
    return normalized.strip("_")


def _explicit_exclusion_reason(data: Mapping[str, Any]) -> str | None:
    excluded = _first_value(data, ("excluded", "exclude"))
    if excluded is not None and _bool_value(excluded):
        return _exclusion_reason(data, "marked_excluded")

    include = _first_value(data, ("include_in_eval", "included", "eligible"))
    if include is not None and not _bool_value(include):
        return _exclusion_reason(data, "include_in_eval_false")
    return None


def _exclusion_reason(data: Mapping[str, Any], default: str) -> str:
    return _string_value(
        _first_value(data, ("exclusion_reason", "exclude_reason", "reason"))
    ) or default


def _add_exclusion(
    overall: _TrackAccumulator,
    track: _TrackAccumulator | None,
    *,
    example_id: str,
    track_key: str | None,
    reason: str,
    excluded_rows: list[dict[str, Any]],
) -> None:
    assert overall.exclusions is not None
    overall.excluded_examples += 1
    overall.exclusions[reason] += 1
    if track is not None:
        assert track.exclusions is not None
        track.excluded_examples += 1
        track.exclusions[reason] += 1
    excluded_rows.append(
        {
            "example_id": example_id,
            "track": track_key,
            "reason": reason,
        }
    )


def _gold_line_id(data: Mapping[str, Any]) -> str | None:
    nested = _nested_mapping(data, ("gold", "label", "expected"))
    return _string_value(
        _first_value(
            data,
            (
                "gold_line_id",
                "label_line_id",
                "expected_line_id",
                "canonical_line_id",
                "line_id",
            ),
        )
    ) or (
        _string_value(
            _first_value(nested, ("line_id", "canonical_line_id")) if nested else None
        )
        if nested
        else None
    )


def _gold_shabad_id(data: Mapping[str, Any]) -> str | None:
    nested = _nested_mapping(data, ("gold", "label", "expected"))
    return _string_value(
        _first_value(
            data,
            (
                "gold_shabad_id",
                "label_shabad_id",
                "expected_shabad_id",
                "canonical_shabad_id",
                "shabad_id",
            ),
        )
    ) or (
        _string_value(
            _first_value(nested, ("shabad_id", "canonical_shabad_id")) if nested else None
        )
        if nested
        else None
    )


def _nested_mapping(
    data: Mapping[str, Any],
    keys: Sequence[str],
) -> Mapping[str, Any] | None:
    for key in keys:
        value = data.get(key)
        if isinstance(value, Mapping):
            return value
        if is_dataclass(value):
            nested = asdict(value)
            if isinstance(nested, Mapping):
                return nested
    return None


def _line_candidates(data: Mapping[str, Any]) -> list[RetrievalCandidate]:
    for key in (
        "predictions",
        "candidates",
        "line_predictions",
        "ranked_lines",
        "top_lines",
    ):
        if key in data and data[key] is not None:
            return [_candidate(item) for item in _candidate_items(data[key])]

    direct_line_id = _string_value(
        _first_value(data, ("predicted_line_id", "top1_line_id", "prediction_line_id"))
    )
    if direct_line_id is not None:
        return [
            RetrievalCandidate(
                line_id=direct_line_id,
                shabad_id=_string_value(
                    _first_value(
                        data,
                        (
                            "predicted_shabad_id",
                            "top1_shabad_id",
                            "prediction_shabad_id",
                        ),
                    )
                ),
                score=_float_value(
                    _first_value(
                        data,
                        ("score", "confidence", "top1_score", "prediction_score"),
                    )
                ),
            )
        ]

    for key in ("top_line_ids", "predicted_line_ids"):
        if key in data and data[key] is not None:
            scores = list(_sequence_value(data.get("top_line_scores")))
            shabad_ids = list(_sequence_value(data.get("top_line_shabad_ids")))
            return [
                RetrievalCandidate(
                    line_id=_string_value(line_id),
                    shabad_id=_string_value(shabad_ids[index])
                    if index < len(shabad_ids)
                    else None,
                    score=_float_value(scores[index]) if index < len(scores) else None,
                )
                for index, line_id in enumerate(_sequence_value(data[key]))
            ]

    return []


def _shabad_candidates(
    data: Mapping[str, Any],
    line_candidates: Sequence[RetrievalCandidate],
) -> list[RetrievalCandidate]:
    for key in (
        "shabad_predictions",
        "ranked_shabads",
        "top_shabads",
    ):
        if key in data and data[key] is not None:
            return [
                _candidate(item)
                for item in _candidate_items(data[key], default_id_key="shabad_id")
            ]

    for key in ("top_shabad_ids", "predicted_shabad_ids"):
        if key in data and data[key] is not None:
            scores = list(_sequence_value(data.get("top_shabad_scores")))
            return [
                RetrievalCandidate(
                    shabad_id=_string_value(shabad_id),
                    score=_float_value(scores[index]) if index < len(scores) else None,
                )
                for index, shabad_id in enumerate(_sequence_value(data[key]))
            ]

    direct_shabad_id = _string_value(
        _first_value(data, ("predicted_shabad_id", "top1_shabad_id", "prediction_shabad_id"))
    )
    if direct_shabad_id is not None:
        return [
            RetrievalCandidate(
                shabad_id=direct_shabad_id,
                score=_float_value(
                    _first_value(
                        data,
                        ("score", "confidence", "top1_score", "prediction_score"),
                    )
                ),
            )
        ]

    seen: set[str] = set()
    derived: list[RetrievalCandidate] = []
    for candidate in line_candidates:
        if candidate.shabad_id is None or candidate.shabad_id in seen:
            continue
        seen.add(candidate.shabad_id)
        derived.append(
            RetrievalCandidate(shabad_id=candidate.shabad_id, score=candidate.score)
        )
    return derived


def _candidate_items(value: Any, *, default_id_key: str = "line_id") -> list[Any]:
    if isinstance(value, Mapping):
        if _looks_like_candidate(value):
            return [value]
        return [
            {default_id_key: key, "score": item_value}
            for key, item_value in value.items()
        ]
    return list(_sequence_value(value))


def _looks_like_candidate(value: Mapping[str, Any]) -> bool:
    return any(
        key in value
        for key in (
            "line_id",
            "predicted_line_id",
            "canonical_line_id",
            "shabad_id",
            "predicted_shabad_id",
            "canonical_shabad_id",
        )
    )


def _candidate(value: Any) -> RetrievalCandidate:
    if isinstance(value, RetrievalCandidate):
        return value
    if is_dataclass(value):
        value = asdict(value)
    if isinstance(value, Mapping):
        return RetrievalCandidate(
            line_id=_string_value(
                _first_value(
                    value,
                    (
                        "line_id",
                        "predicted_line_id",
                        "canonical_line_id",
                        "candidate_line_id",
                    ),
                )
            ),
            shabad_id=_string_value(
                _first_value(
                    value,
                    (
                        "shabad_id",
                        "predicted_shabad_id",
                        "canonical_shabad_id",
                        "candidate_shabad_id",
                    ),
                )
            ),
            score=_float_value(
                _first_value(value, ("score", "confidence", "similarity", "line_score"))
            ),
        )
    return RetrievalCandidate(line_id=_string_value(value))


def _first_value(data: Mapping[str, Any], keys: Sequence[str]) -> Any:
    for key in keys:
        if key in data and data[key] is not None:
            return data[key]
    return None


def _sequence_value(value: Any) -> tuple[Any, ...]:
    if value is None:
        return ()
    if isinstance(value, str):
        return (value,)
    if isinstance(value, Sequence):
        return tuple(value)
    return tuple(value)


def _string_value(value: Any) -> str | None:
    if value is None:
        return None
    text = str(value).strip()
    return text or None


def _float_value(value: Any) -> float | None:
    if value is None:
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _bool_value(value: Any) -> bool:
    if isinstance(value, str):
        return value.strip().lower() in {"1", "true", "yes", "y", "include", "included"}
    return bool(value)


def _summary_markdown_cells(row: Mapping[str, Any], top_ks: Sequence[int]) -> list[str]:
    coverage = row.get("coverage", {})
    false_confidence = row.get("false_confidence", {})
    cells = [
        str(row.get("label", "")),
        str(_int_from_mapping(coverage, "input_examples")),
        str(_int_from_mapping(coverage, "evaluated_examples")),
        str(_int_from_mapping(coverage, "excluded_examples")),
        _percent(float(coverage.get("prediction_coverage", 0.0)))
        if isinstance(coverage, Mapping)
        else "0.0%",
    ]
    line_metrics = row.get("line_top_k_accuracy", {})
    shabad_metrics = row.get("shabad_top_k_accuracy", {})
    cells.extend(_metric_cell(line_metrics, k) for k in top_ks)
    cells.extend(_metric_cell(shabad_metrics, k) for k in top_ks)
    cells.append(
        f"{_int_from_mapping(false_confidence, 'wrong_confident_top1')} "
        f"({_percent(float(false_confidence.get('rate', 0.0)))})"
        if isinstance(false_confidence, Mapping)
        else "0 (0.0%)"
    )
    return cells


def _metric_cell(metrics: Any, k: int) -> str:
    if not isinstance(metrics, Mapping):
        return "0/0 (0.0%)"
    metric = metrics.get(f"top_{k}", {})
    if not isinstance(metric, Mapping):
        return "0/0 (0.0%)"
    return (
        f"{_int_from_mapping(metric, 'correct')}/"
        f"{_int_from_mapping(metric, 'total')} "
        f"({_percent(float(metric.get('accuracy', 0.0)))})"
    )


def _int_from_mapping(data: Any, key: str) -> int:
    if not isinstance(data, Mapping):
        return 0
    try:
        return int(data.get(key, 0))
    except (TypeError, ValueError):
        return 0


def _exclusion_rows(report: Mapping[str, Any]) -> list[tuple[str, str, int]]:
    rows: list[tuple[str, str, int]] = []
    for scope in (report.get("overall", {}),):
        if isinstance(scope, Mapping):
            rows.extend(_scope_exclusion_rows(scope))
    tracks = report.get("tracks", {})
    if isinstance(tracks, Mapping):
        for track_key in (
            SEEN_LINE_HELD_OUT_VIDEO_TRACK,
            UNSEEN_LINE_ZERO_SHOT_FULL_CORPUS_TRACK,
        ):
            scope = tracks.get(track_key, {})
            if isinstance(scope, Mapping):
                rows.extend(_scope_exclusion_rows(scope))
    return rows


def _scope_exclusion_rows(scope: Mapping[str, Any]) -> list[tuple[str, str, int]]:
    label = str(scope.get("label", ""))
    exclusions = scope.get("exclusions", {})
    if not isinstance(exclusions, Mapping):
        return []
    return [(label, str(reason), int(count)) for reason, count in exclusions.items()]


def _markdown_row(cells: Sequence[str]) -> str:
    return "| " + " | ".join(_escape_markdown_cell(cell) for cell in cells) + " |"


def _escape_markdown_cell(value: str) -> str:
    return str(value).replace("|", "\\|")


def _percent(value: float) -> str:
    return f"{value:.1%}"


def _format_float(value: float) -> str:
    return f"{value:g}"
