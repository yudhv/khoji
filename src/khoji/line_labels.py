from __future__ import annotations

import csv
from pathlib import Path
from typing import Any

from .models import Line, Shabad


LABEL_STATES = ("line", "repeat", "non_lexical", "silence", "uncertain")

LINE_LABEL_COLUMNS = (
    "segment_id",
    "recording_id",
    "audio_path",
    "shabad_id",
    "line_id",
    "line_order",
    "start_s",
    "end_s",
    "state",
    "word_start_index",
    "word_end_index",
    "phrase_note",
    "segment_type",
    "include_in_eval",
    "text",
    "punjabi_translation",
    "english_translation",
    "notes",
)


def build_line_label_template_rows(
    shabad: Shabad,
    *,
    recording_id: str,
    audio_path: str = "",
) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for line in shabad.lines:
        rows.append(
            {
                "segment_id": f"{recording_id}_{line.order:03d}",
                "recording_id": recording_id,
                "audio_path": audio_path,
                "shabad_id": shabad.shabad_id,
                "line_id": line.line_id,
                "line_order": line.order,
                "start_s": "",
                "end_s": "",
                "state": "line",
                "word_start_index": "",
                "word_end_index": "",
                "phrase_note": "",
                "segment_type": "vocal",
                "include_in_eval": "yes",
                "text": line.gurmukhi or line.transliteration,
                "punjabi_translation": _translation_for_line(line, "Punjabi"),
                "english_translation": _translation_for_line(line, "English"),
                "notes": "",
            }
        )
    return rows


def write_line_label_template(
    rows: list[dict[str, Any]],
    path: str | Path,
) -> None:
    write_line_label_rows(rows, path)


def load_line_label_rows(path: str | Path) -> list[dict[str, str]]:
    label_path = Path(path)
    if not label_path.exists():
        return []
    with label_path.open(encoding="utf-8", newline="") as file:
        reader = csv.DictReader(file, delimiter="\t")
        return [_normalize_label_row(dict(row)) for row in reader]


def write_line_label_rows(rows: list[dict[str, Any]], path: str | Path) -> None:
    output_path = Path(path)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    with output_path.open("w", encoding="utf-8", newline="") as output:
        writer = csv.DictWriter(
            output,
            fieldnames=LINE_LABEL_COLUMNS,
            delimiter="\t",
            extrasaction="ignore",
        )
        writer.writeheader()
        writer.writerows(rows)


def label_segments(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [
        _normalize_label_row(dict(row))
        for row in rows
        if str(row.get("start_s", "")).strip()
    ]


def apply_line_click(
    rows: list[dict[str, Any]],
    shabad: Shabad,
    *,
    recording_id: str,
    audio_path: str,
    line_id: str,
    time_s: float,
    state: str = "line",
    word_start_index: int | str | None = None,
    word_end_index: int | str | None = None,
    phrase_note: str = "",
    text: str | None = None,
    word_units: list[str] | None = None,
    replace_active: bool = False,
) -> list[dict[str, Any]]:
    if time_s < 0:
        raise ValueError("Label timestamp must be >= 0")
    label_state = _normalize_state(state)
    line = _line_by_id(shabad, line_id)
    word_start, word_end = _normalize_word_range(
        word_start_index,
        word_end_index,
        word_count=len(word_units or []),
    )
    segments = label_segments(rows)
    if replace_active:
        replaced = _replace_active_segment(
            segments,
            shabad,
            line,
            recording_id=recording_id,
            audio_path=audio_path,
            time_s=time_s,
            state=label_state,
            word_start_index=word_start,
            word_end_index=word_end,
            phrase_note=phrase_note,
            text=text,
        )
        if replaced:
            return segments
    _close_open_segment(segments, time_s)
    segments.append(
        _segment_row(
            shabad,
            line,
            recording_id=recording_id,
            audio_path=audio_path,
            sequence=len(segments) + 1,
            start_s=time_s,
            end_s="",
            state=label_state,
            word_start_index=word_start,
            word_end_index=word_end,
            phrase_note=phrase_note,
            segment_type="vocal",
            include_in_eval="yes",
            text=text,
            notes="",
        )
    )
    return segments


def finish_open_segment(
    rows: list[dict[str, Any]],
    *,
    time_s: float,
) -> list[dict[str, Any]]:
    if time_s < 0:
        raise ValueError("Label timestamp must be >= 0")
    segments = label_segments(rows)
    _close_open_segment(segments, time_s)
    return segments


def reset_label_rows() -> list[dict[str, Any]]:
    return []


def _segment_row(
    shabad: Shabad,
    line: Line,
    *,
    recording_id: str,
    audio_path: str,
    sequence: int,
    start_s: float,
    end_s: str | float,
    state: str,
    word_start_index: str,
    word_end_index: str,
    phrase_note: str,
    segment_type: str,
    include_in_eval: str,
    text: str | None,
    notes: str,
) -> dict[str, Any]:
    label_state = _normalize_state(state)
    return {
        "segment_id": f"{recording_id}_{sequence:04d}",
        "recording_id": recording_id,
        "audio_path": audio_path,
        "shabad_id": shabad.shabad_id,
        "line_id": line.line_id,
        "line_order": line.order,
        "start_s": format_seconds(start_s),
        "end_s": format_seconds(end_s) if isinstance(end_s, (int, float)) else end_s,
        "state": label_state,
        "word_start_index": word_start_index,
        "word_end_index": word_end_index,
        "phrase_note": phrase_note,
        "segment_type": _segment_type_for_state(label_state, segment_type),
        "include_in_eval": include_in_eval,
        "text": text or line.gurmukhi or line.transliteration,
        "punjabi_translation": _translation_for_line(line, "Punjabi"),
        "english_translation": _translation_for_line(line, "English"),
        "notes": notes,
    }


def _close_open_segment(rows: list[dict[str, Any]], time_s: float) -> None:
    if not rows:
        return
    last = rows[-1]
    if str(last.get("end_s", "")).strip():
        return
    start_s = _parse_seconds(last.get("start_s", "0"))
    if time_s < start_s:
        raise ValueError("Label timestamp cannot move backward")
    last["end_s"] = format_seconds(time_s)


def _replace_active_segment(
    rows: list[dict[str, Any]],
    shabad: Shabad,
    line: Line,
    *,
    recording_id: str,
    audio_path: str,
    time_s: float,
    state: str,
    word_start_index: str,
    word_end_index: str,
    phrase_note: str,
    text: str | None,
) -> bool:
    for index, row in enumerate(rows):
        start_s = _parse_seconds(row.get("start_s", "0"))
        raw_end = str(row.get("end_s", "")).strip()
        end_s = float("inf") if not raw_end else _parse_seconds(raw_end)
        if time_s < start_s or time_s >= end_s:
            continue
        replacement = _segment_row(
            shabad,
            line,
            recording_id=recording_id,
            audio_path=audio_path,
            sequence=index + 1,
            start_s=start_s,
            end_s=raw_end,
            state=state,
            word_start_index=word_start_index,
            word_end_index=word_end_index,
            phrase_note=phrase_note,
            segment_type=str(row.get("segment_type", "vocal")),
            include_in_eval=str(row.get("include_in_eval", "yes")),
            text=text,
            notes=str(row.get("notes", "")),
        )
        replacement["segment_id"] = row.get("segment_id") or replacement["segment_id"]
        rows[index] = replacement
        return True
    return False


def _line_by_id(shabad: Shabad, line_id: str) -> Line:
    for line in shabad.lines:
        if line.line_id == line_id:
            return line
    raise ValueError(f"Line {line_id} is not part of shabad {shabad.shabad_id}")


def _parse_seconds(value: Any) -> float:
    try:
        return float(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"Invalid timestamp: {value}") from exc


def format_seconds(value: float) -> str:
    return f"{value:.3f}".rstrip("0").rstrip(".")


def _normalize_label_row(row: dict[str, Any]) -> dict[str, Any]:
    normalized = dict(row)
    normalized["state"] = _normalize_state(normalized.get("state", "line"))
    normalized["word_start_index"] = _normalize_optional_index(
        normalized.get("word_start_index", "")
    )
    normalized["word_end_index"] = _normalize_optional_index(
        normalized.get("word_end_index", "")
    )
    normalized.setdefault("phrase_note", "")
    normalized.setdefault("segment_type", _segment_type_for_state(normalized["state"], "vocal"))
    return normalized


def _normalize_state(value: Any) -> str:
    state = str(value or "line").strip().casefold()
    if state not in LABEL_STATES:
        raise ValueError(
            "Unknown label state: "
            f"{value}. Expected one of: {', '.join(LABEL_STATES)}"
        )
    return state


def _normalize_word_range(
    start: int | str | None,
    end: int | str | None,
    *,
    word_count: int,
) -> tuple[str, str]:
    start_text = _normalize_optional_index(start)
    end_text = _normalize_optional_index(end)
    if not start_text and not end_text:
        return "", ""
    if not start_text or not end_text:
        raise ValueError("Word range requires both start and end indexes")
    start_index = int(start_text)
    end_index = int(end_text)
    if start_index < 0 or end_index <= start_index:
        raise ValueError("Word range must use 0-based start and exclusive end indexes")
    if word_count and end_index > word_count:
        raise ValueError(f"Word range exceeds line word count: {start_index}:{end_index}")
    return start_text, end_text


def _normalize_optional_index(value: Any) -> str:
    if value is None:
        return ""
    raw = str(value).strip()
    if not raw:
        return ""
    try:
        return str(int(raw))
    except ValueError as exc:
        raise ValueError(f"Invalid word index: {value}") from exc


def _segment_type_for_state(state: str, fallback: str) -> str:
    if state == "silence":
        return "silence"
    if state in {"non_lexical", "uncertain"}:
        return state
    return fallback or "vocal"


def _translation_for_line(line: Line, language: str) -> str:
    for translation in line.metadata.get("translations", []):
        if translation.get("language") == language:
            return str(translation.get("text", ""))
    if language == "English":
        return line.english
    return ""
