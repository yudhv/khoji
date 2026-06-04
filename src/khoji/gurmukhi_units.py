from __future__ import annotations

import json
import re
import unicodedata
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Iterable

from .models import Shabad


DEFAULT_GURMUKHI_UNITS_PATH = Path("data/derived/sggs_gurmukhi_units.jsonl")

GURMUKHI_START = "\u0a00"
GURMUKHI_END = "\u0a7f"
VIRAMA = "੍"
ZERO_WIDTH_CHARS = {"\u200c", "\u200d"}

_ASCII_BASE_LETTERS = "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ|^&Îîï\\"
_ASCII_SIHARI_PATTERN = re.compile(r"(i)([" + re.escape(_ASCII_BASE_LETTERS) + r"])")

_ASCII_TO_SANT_LIPI_REPLACEMENTS = (
    ("ˆØI", "ਂ\u200dੀ"),
    ("<>", "ੴ"),
    ("Åå", "ੴ"),
    ("<", "ੴ"),
    (">", "☬"),
    ("Å", "ੴ"),
    ("å", "ੴ"),
)

# Mapping follows the MIT-licensed Shabad OS gurmukhi-utils legacy font map.
_ASCII_TO_SANT_LIPI_TRANSLATION_MAP = {
    "a": "ੳ",
    "b": "ਬ",
    "c": "ਚ",
    "d": "ਦ",
    "e": "ੲ",
    "f": "ਡ",
    "g": "ਗ",
    "h": "ਹ",
    "i": "ਿ",
    "j": "ਜ",
    "k": "ਕ",
    "l": "ਲ",
    "m": "ਮ",
    "n": "ਨ",
    "o": "ੋ",
    "p": "ਪ",
    "q": "ਤ",
    "r": "ਰ",
    "s": "ਸ",
    "t": "ਟ",
    "u": "ੁ",
    "v": "ਵ",
    "w": "ਾ",
    "x": "ਣ",
    "y": "ੇ",
    "z": "ਜ਼",
    "A": "ਅ",
    "B": "ਭ",
    "C": "ਛ",
    "D": "ਧ",
    "E": "ਓ",
    "F": "ਢ",
    "G": "ਘ",
    "H": "੍ਹ",
    "I": "ੀ",
    "J": "ਝ",
    "K": "ਖ",
    "L": "ਲ਼",
    "M": "ੰ",
    "N": "ਂ",
    "O": "ੌ",
    "P": "ਫ",
    "Q": "ਥ",
    "R": "੍ਰ",
    "S": "ਸ਼",
    "T": "ਠ",
    "U": "ੂ",
    "V": "ੜ",
    "W": "ਾਂ",
    "X": "ਯ",
    "Y": "ੈ",
    "Z": "ਗ਼",
    "0": "੦",
    "1": "੧",
    "2": "੨",
    "3": "੩",
    "4": "੪",
    "5": "੫",
    "6": "੬",
    "7": "੭",
    "8": "੮",
    "9": "੯",
    "[": "।",
    "]": "॥",
    "\\": "ਞ",
    "|": "ਙ",
    "`": "ੱ",
    "~": "ੱ",
    "@": "ੑ",
    "^": "ਖ਼",
    "&": "ਫ਼",
    "†": "੍ਟ",
    "ü": "ੁ",
    "®": "੍ਰ",
    "´": "ੵ",
    "¨": "ੂ",
    "µ": "ੰ",
    "æ": "਼",
    "¡": "ੴ",
    "ƒ": "ਨੂੰ",
    "œ": "੍ਤ",
    "Í": "੍ਵ",
    "Ï": "ੵ",
    "Ò": "॥",
    "Ú": "ਃ",
    "ˆ": "ਂ",
    "˜": "੍ਨ",
    "§": "੍ਹੂ",
    "¤": "ੱ",
    "ç": "੍ਚ",
    "Ç": "☬",
    "‚": "❁",
    "Æ": "",
    "Ø": "",
    "ÿ": "",
    "Œ": "",
    "‰": "",
    "Ó": "",
    "Ô": "",
    "Î": "\ufe00ਯ",
    "ï": "\ufe01ਯ",
    "î": "\ufe00\ufe01ਯ",
}

_ASCII_TRANSLATION_ORD = {
    ord(key): value for key, value in _ASCII_TO_SANT_LIPI_TRANSLATION_MAP.items()
}

_UNICODE_TO_SANT_LIPI_REPLACEMENTS = (("੍ਯ", "\ufe00ਯ"),)
_SANT_LIPI_TO_UNICODE_REPLACEMENTS = (
    ("\ufe00\ufe01ਯ", "੍ਯ"),
    ("\ufe00ਯ", "੍ਯ"),
    ("\ufe01ਯ", "ਯ"),
    ("ਂ\u200dੀ", "ੀਂ"),
)

_BASE_LETTER_MODIFIERS = ["਼", "ੑ", "ੵ"]
_ORDERED_VOWELS = ["ਿ", "ੇ", "ੈ", "ੋ", "ੌ", "ੁ", "ੂ", "ਾ", "ੀ"]
_ORDERED_MODIFIERS = ["ਁ", "ੱ", "ਂ", "ੰ", "ਃ"]
_BELOW_LETTERS = "ਹਰਵਟਤਨਚ"
_VARIATION_SELECTORS = [
    "\ufe00",
    "\ufe01",
    "\ufe02",
    "\ufe03",
    "\ufe04",
    "\ufe05",
    "\ufe06",
    "\ufe07",
    "\ufe08",
    "\ufe09",
    "\ufe0a",
    "\ufe0b",
    "\ufe0c",
    "\ufe0d",
]
_BINDI_BEFORE_BIHARI = "ਂ\u200dੀ"

_GENERATED_MARKS = "".join(
    _BASE_LETTER_MODIFIERS + _ORDERED_VOWELS + _ORDERED_MODIFIERS + list(ZERO_WIDTH_CHARS)
)
_DIACRITIC_PATTERN = re.compile(
    f"([{re.escape(_GENERATED_MARKS)}]*)?"
    f"({VIRAMA}[{_BELOW_LETTERS}])?"
    f"([{re.escape(_GENERATED_MARKS)}]*)?"
)
_DIACRITIC_ORDER = (
    _BASE_LETTER_MODIFIERS
    + [VIRAMA]
    + list(_BELOW_LETTERS)
    + _ORDERED_VOWELS
    + _ORDERED_MODIFIERS
    + sorted(ZERO_WIDTH_CHARS)
)
_DIACRITIC_ORDER_INDEX = {
    char: index for index, char in enumerate(_DIACRITIC_ORDER)
}
_VARIATION_SELECTOR_PATTERN = re.compile(
    f"([{''.join(_VARIATION_SELECTORS)}]*)([{GURMUKHI_START}-{GURMUKHI_END}])"
)
_VARIATION_SELECTOR_INDEX = {
    char: index for index, char in enumerate(_VARIATION_SELECTORS)
}

_UNICODE_SANITIZATION_MAP = {
    "\u0a73\u0a4b": "ਓ",
    "\u0a05\u0a3e": "ਆ",
    "\u0a72\u0a3f": "ਇ",
    "\u0a72\u0a40": "ਈ",
    "\u0a73\u0a41": "ਉ",
    "\u0a73\u0a42": "ਊ",
    "\u0a72\u0a47": "ਏ",
    "\u0a05\u0a48": "ਐ",
    "\u0a05\u0a4c": "ਔ",
    "\u0a32\u0a3c": "ਲ਼",
    "\u0a38\u0a3c": "ਸ਼",
    "\u0a16\u0a3c": "ਖ਼",
    "\u0a17\u0a3c": "ਗ਼",
    "\u0a1c\u0a3c": "ਜ਼",
    "\u0a2b\u0a3c": "ਫ਼",
    "\u0a71\u0a02": "ਁ",
}

_WORD_PATTERN = re.compile(f"[{GURMUKHI_START}-{GURMUKHI_END}]+")
_LATIN_PATTERN = re.compile(r"[A-Za-z]")


class GurmukhiUnitsError(ValueError):
    pass


@dataclass(frozen=True)
class GurmukhiUnitRecord:
    shabad_id: str
    line_id: str
    line_order: int
    section: str
    is_refrain: bool
    source_gurmukhi: str
    source_gurmukhi_encoding: str
    gurmukhi: str
    normalized_gurmukhi: str
    word_units: list[str]
    akhar_units: list[str]
    sub_akhar_units: list[str]
    unit_ids: list[int]

    @classmethod
    def from_mapping(cls, data: dict) -> "GurmukhiUnitRecord":
        return cls(
            shabad_id=str(data["shabad_id"]),
            line_id=str(data["line_id"]),
            line_order=int(data["line_order"]),
            section=str(data.get("section", "")),
            is_refrain=bool(data.get("is_refrain", False)),
            source_gurmukhi=str(data.get("source_gurmukhi", "")),
            source_gurmukhi_encoding=str(data.get("source_gurmukhi_encoding", "")),
            gurmukhi=str(data["gurmukhi"]),
            normalized_gurmukhi=str(data["normalized_gurmukhi"]),
            word_units=[str(value) for value in data.get("word_units", [])],
            akhar_units=[str(value) for value in data.get("akhar_units", [])],
            sub_akhar_units=[str(value) for value in data.get("sub_akhar_units", [])],
            unit_ids=[int(value) for value in data.get("unit_ids", [])],
        )

    def to_dict(self) -> dict:
        return asdict(self)


def legacy_gurmukhi_to_unicode(text: str) -> str:
    """Convert Shabad OS/Open Gurbani Akhar legacy text to Unicode Gurmukhi."""
    converted = text
    for key, value in _UNICODE_TO_SANT_LIPI_REPLACEMENTS:
        converted = converted.replace(key, value)

    converted = _ASCII_SIHARI_PATTERN.sub(r"\2\1", converted)

    for key, value in _ASCII_TO_SANT_LIPI_REPLACEMENTS:
        converted = converted.replace(key, value)

    converted = converted.translate(_ASCII_TRANSLATION_ORD)
    converted = normalize_unicode_gurmukhi(converted)

    for key, value in _SANT_LIPI_TO_UNICODE_REPLACEMENTS:
        converted = converted.replace(key, value)

    return normalize_unicode_gurmukhi(converted)


def normalize_unicode_gurmukhi(text: str) -> str:
    normalized = unicodedata.normalize("NFC", text)
    normalized = _sort_diacritics(normalized)
    normalized = _sort_variation_selectors(normalized)
    for key, value in _UNICODE_SANITIZATION_MAP.items():
        normalized = normalized.replace(key, value)
    return unicodedata.normalize("NFC", normalized)


def normalize_model_gurmukhi(text: str) -> str:
    return " ".join(tokenize_word_units(text))


def tokenize_word_units(text: str) -> list[str]:
    return _WORD_PATTERN.findall(normalize_unicode_gurmukhi(text))


def tokenize_akhar_units(text: str) -> list[str]:
    units: list[str] = []
    for word in tokenize_word_units(text):
        units.extend(_tokenize_word_akhar_units(word))
    return units


def tokenize_sub_akhar_units(text: str) -> list[str]:
    return [
        char
        for word in tokenize_word_units(text)
        for char in word
        if char not in ZERO_WIDTH_CHARS
    ]


def compile_gurmukhi_unit_records(shabads: Iterable[Shabad]) -> list[GurmukhiUnitRecord]:
    pending: list[tuple[dict, list[str]]] = []
    vocabulary: set[str] = set()

    for shabad in shabads:
        for line in shabad.lines:
            source_gurmukhi = line.gurmukhi
            gurmukhi = legacy_gurmukhi_to_unicode(source_gurmukhi)
            normalized_gurmukhi = normalize_model_gurmukhi(gurmukhi)
            word_units = tokenize_word_units(gurmukhi)
            akhar_units = tokenize_akhar_units(gurmukhi)
            sub_akhar_units = tokenize_sub_akhar_units(gurmukhi)
            vocabulary.update(akhar_units)
            pending.append(
                (
                    {
                        "shabad_id": shabad.shabad_id,
                        "line_id": line.line_id,
                        "line_order": line.order,
                        "section": line.section,
                        "is_refrain": line.is_refrain,
                        "source_gurmukhi": source_gurmukhi,
                        "source_gurmukhi_encoding": _source_gurmukhi_encoding(line.metadata),
                        "gurmukhi": gurmukhi,
                        "normalized_gurmukhi": normalized_gurmukhi,
                        "word_units": word_units,
                        "akhar_units": akhar_units,
                        "sub_akhar_units": sub_akhar_units,
                    },
                    akhar_units,
                )
            )

    unit_ids_by_akhar = {
        unit: index for index, unit in enumerate(sorted(vocabulary), start=1)
    }
    records = [
        GurmukhiUnitRecord(
            **payload,
            unit_ids=[unit_ids_by_akhar[unit] for unit in akhar_units],
        )
        for payload, akhar_units in pending
    ]
    validate_gurmukhi_unit_records(records)
    return records


def validate_gurmukhi_unit_records(records: Iterable[GurmukhiUnitRecord]) -> None:
    problems: list[str] = []
    seen_lines: set[str] = set()

    for record in records:
        if record.line_id in seen_lines:
            problems.append(f"Duplicate line_id: {record.line_id}")
        seen_lines.add(record.line_id)

        for field_name in ("gurmukhi", "normalized_gurmukhi"):
            value = getattr(record, field_name)
            if _LATIN_PATTERN.search(value):
                problems.append(f"{field_name} contains Latin text: {record.line_id}")

        for field_name in ("word_units", "akhar_units", "sub_akhar_units"):
            values = getattr(record, field_name)
            if not values:
                problems.append(f"{field_name} is empty: {record.line_id}")
            if any(_LATIN_PATTERN.search(value) for value in values):
                problems.append(f"{field_name} contains Latin text: {record.line_id}")

        if len(record.unit_ids) != len(record.akhar_units):
            problems.append(f"unit_ids length mismatch: {record.line_id}")

    if problems:
        raise GurmukhiUnitsError("\n".join(problems))


def write_gurmukhi_unit_records(
    records: Iterable[GurmukhiUnitRecord],
    path: str | Path,
) -> None:
    output_path = Path(path)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    with output_path.open("w", encoding="utf-8") as output:
        for record in records:
            output.write(
                json.dumps(record.to_dict(), ensure_ascii=False, separators=(",", ":"))
            )
            output.write("\n")


def load_gurmukhi_unit_records(path: str | Path) -> list[GurmukhiUnitRecord]:
    input_path = Path(path)
    if not input_path.exists():
        raise GurmukhiUnitsError(f"Gurmukhi units file does not exist: {input_path}")

    records: list[GurmukhiUnitRecord] = []
    for line_number, raw_line in enumerate(
        input_path.read_text(encoding="utf-8").splitlines(),
        1,
    ):
        line = raw_line.strip()
        if not line:
            continue
        try:
            payload = json.loads(line)
        except json.JSONDecodeError as exc:
            raise GurmukhiUnitsError(
                f"Invalid Gurmukhi units JSONL line {line_number}: {exc}"
            ) from exc
        if not isinstance(payload, dict):
            raise GurmukhiUnitsError(
                f"Gurmukhi units JSONL line {line_number} must be an object"
            )
        records.append(GurmukhiUnitRecord.from_mapping(payload))

    validate_gurmukhi_unit_records(records)
    return records


def _source_gurmukhi_encoding(metadata: dict) -> str:
    encoding = str(metadata.get("gurmukhi_encoding", "")).casefold()
    if "shabad os" in encoding or "not unicode" in encoding:
        return "shabados_legacy"
    return "unicode"


def _tokenize_word_akhar_units(word: str) -> list[str]:
    units: list[str] = []
    current = ""
    joins_next = False

    for char in word:
        category = unicodedata.category(char)
        is_mark = category.startswith("M") or char in ZERO_WIDTH_CHARS
        if not current:
            current = char
            joins_next = char == VIRAMA
            continue

        if is_mark or joins_next:
            current += char
        else:
            units.append(current)
            current = char

        joins_next = char == VIRAMA

    if current:
        units.append(current)
    return units


def _sort_diacritics(text: str) -> str:
    def sort_match(match: re.Match[str]) -> str:
        value = match.group()
        if len(value) <= 1:
            return value
        has_bindi_before_bihari = _BINDI_BEFORE_BIHARI in value
        if has_bindi_before_bihari:
            value = value.replace(_BINDI_BEFORE_BIHARI, "")
        ordered = "".join(
            sorted(value, key=lambda char: _DIACRITIC_ORDER_INDEX.get(char, 999))
        )
        if has_bindi_before_bihari:
            ordered += _BINDI_BEFORE_BIHARI
        return ordered

    return _DIACRITIC_PATTERN.sub(sort_match, text)


def _sort_variation_selectors(text: str) -> str:
    def sort_match(match: re.Match[str]) -> str:
        selectors = match.group(1)
        gurmukhi = match.group(2)
        return "".join(
            sorted(selectors, key=lambda char: _VARIATION_SELECTOR_INDEX[char])
        ) + gurmukhi

    return _VARIATION_SELECTOR_PATTERN.sub(sort_match, text)
