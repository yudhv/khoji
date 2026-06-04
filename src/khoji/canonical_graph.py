from __future__ import annotations

import math
from dataclasses import asdict, dataclass
from typing import Iterable

from .gurmukhi_units import (
    GurmukhiUnitRecord,
    normalize_model_gurmukhi,
    tokenize_akhar_units,
    tokenize_word_units,
)


LINE_STATE_KINDS = {"line_start", "line_continue", "line_end"}
SPECIAL_STATE_KINDS = {"non_lexical", "silence", "uncertain", "wait"}
PHRASE_STATE_KIND = "repeat_phrase"
RAHAO_STATE_KIND = "rahao_return"
ALL_STATE_KINDS = (
    LINE_STATE_KINDS | SPECIAL_STATE_KINDS | {PHRASE_STATE_KIND, RAHAO_STATE_KIND}
)
DEFAULT_BACKWARD_PHRASE_LIMIT = 2


class CanonicalGraphError(ValueError):
    pass


@dataclass(frozen=True)
class WordRange:
    start: int
    end: int

    def __post_init__(self) -> None:
        if self.start < 0 or self.end <= self.start:
            raise CanonicalGraphError(f"Invalid word range: {self.start}:{self.end}")

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass(frozen=True)
class GraphState:
    kind: str
    line_id: str | None = None
    word_range: WordRange | None = None

    def __post_init__(self) -> None:
        if self.kind not in ALL_STATE_KINDS:
            raise CanonicalGraphError(f"Unknown graph state kind: {self.kind}")
        if self.kind in LINE_STATE_KINDS | {PHRASE_STATE_KIND, RAHAO_STATE_KIND}:
            if not self.line_id:
                raise CanonicalGraphError(f"{self.kind} requires line_id")
        if self.kind == PHRASE_STATE_KIND and self.word_range is None:
            raise CanonicalGraphError("repeat_phrase requires word_range")
        if self.kind != PHRASE_STATE_KIND and self.word_range is not None:
            raise CanonicalGraphError(f"{self.kind} cannot have word_range")

    def to_dict(self) -> dict:
        return {
            "kind": self.kind,
            "line_id": self.line_id,
            "word_range": self.word_range.to_dict() if self.word_range else None,
        }


@dataclass(frozen=True)
class TransitionDecision:
    allowed: bool
    cost: float
    reason: str

    def to_dict(self) -> dict:
        return {
            "allowed": self.allowed,
            "cost": self.cost,
            "reason": self.reason,
        }


@dataclass(frozen=True)
class PathValidation:
    valid: bool
    transitions: list[TransitionDecision]
    invalid_index: int | None = None

    def to_dict(self) -> dict:
        return {
            "valid": self.valid,
            "invalid_index": self.invalid_index,
            "transitions": [transition.to_dict() for transition in self.transitions],
        }


@dataclass(frozen=True)
class LineMatch:
    shabad_id: str
    line_id: str
    line_order: int
    gurmukhi: str
    normalized_gurmukhi: str

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass(frozen=True)
class PhraseMatch:
    shabad_id: str
    line_id: str
    line_order: int
    word_range: WordRange
    phrase: str
    line_gurmukhi: str

    def to_dict(self) -> dict:
        return {
            "shabad_id": self.shabad_id,
            "line_id": self.line_id,
            "line_order": self.line_order,
            "word_range": self.word_range.to_dict(),
            "phrase": self.phrase,
            "line_gurmukhi": self.line_gurmukhi,
        }


@dataclass(frozen=True)
class UnitMatch:
    shabad_id: str
    line_id: str
    line_order: int
    unit_start: int
    unit_end: int
    units: list[str]
    unit_ids: list[int]
    line_gurmukhi: str

    def to_dict(self) -> dict:
        return asdict(self)


class CanonicalShabadGraph:
    def __init__(
        self,
        records: Iterable[GurmukhiUnitRecord],
        *,
        backward_phrase_limit: int = DEFAULT_BACKWARD_PHRASE_LIMIT,
    ) -> None:
        self.records = tuple(sorted(records, key=lambda record: record.line_order))
        if not self.records:
            raise CanonicalGraphError("Canonical shabad graph requires at least one line")
        shabad_ids = {record.shabad_id for record in self.records}
        if len(shabad_ids) != 1:
            raise CanonicalGraphError("Canonical shabad graph records must share shabad_id")
        self.shabad_id = self.records[0].shabad_id
        self.backward_phrase_limit = backward_phrase_limit
        self.by_line_id = {record.line_id: record for record in self.records}
        if len(self.by_line_id) != len(self.records):
            raise CanonicalGraphError(f"Duplicate line_id in shabad graph: {self.shabad_id}")
        self._order_by_line_id = {
            record.line_id: index for index, record in enumerate(self.records)
        }
        self._refrain_line_ids = {
            record.line_id
            for record in self.records
            if record.is_refrain or record.section.casefold() == "rahao"
        }

    @classmethod
    def from_index(
        cls,
        index: "CanonicalGurmukhiIndex",
        shabad_id: str,
        *,
        backward_phrase_limit: int = DEFAULT_BACKWARD_PHRASE_LIMIT,
    ) -> "CanonicalShabadGraph":
        return cls(
            index.records_for_shabad(shabad_id),
            backward_phrase_limit=backward_phrase_limit,
        )

    def transition(self, current: GraphState, candidate: GraphState) -> TransitionDecision:
        self._assert_state_line(current)
        self._assert_state_line(candidate)

        if current.kind == "uncertain" or candidate.kind == "uncertain":
            return TransitionDecision(True, 5.0, "uncertain_state")

        if current.kind == "wait":
            if candidate.kind == "wait":
                return TransitionDecision(True, 0.0, "wait_holds")
            return TransitionDecision(False, math.inf, "wait_must_hold")

        if candidate.kind == "wait":
            return TransitionDecision(True, 1.0, "wait_after_state")

        if current.kind in {"non_lexical", "silence"}:
            return self._transition_from_interruption(current, candidate)

        if candidate.kind in {"non_lexical", "silence"}:
            return TransitionDecision(True, 1.0, f"{candidate.kind}_after_state")

        if candidate.kind == RAHAO_STATE_KIND:
            if candidate.line_id in self._refrain_line_ids:
                return TransitionDecision(True, 0.25, "rahao_return")
            return TransitionDecision(False, math.inf, "target_line_is_not_rahao")

        if current.kind == PHRASE_STATE_KIND:
            return self._transition_from_phrase(current, candidate)

        if current.kind in LINE_STATE_KINDS:
            return self._transition_from_line(current, candidate)

        return TransitionDecision(False, math.inf, "unsupported_transition")

    def validate_path(self, states: Iterable[GraphState]) -> PathValidation:
        state_list = list(states)
        transitions: list[TransitionDecision] = []
        for index in range(1, len(state_list)):
            transition = self.transition(state_list[index - 1], state_list[index])
            transitions.append(transition)
            if not transition.allowed:
                return PathValidation(
                    valid=False,
                    transitions=transitions,
                    invalid_index=index,
                )
        return PathValidation(valid=True, transitions=transitions)

    def line_start(self, line_id: str) -> GraphState:
        return GraphState("line_start", line_id=line_id)

    def line_continue(self, line_id: str) -> GraphState:
        return GraphState("line_continue", line_id=line_id)

    def line_end(self, line_id: str) -> GraphState:
        return GraphState("line_end", line_id=line_id)

    def repeat_phrase(self, line_id: str, start: int, end: int) -> GraphState:
        self._assert_word_range(line_id, WordRange(start, end))
        return GraphState(
            PHRASE_STATE_KIND,
            line_id=line_id,
            word_range=WordRange(start, end),
        )

    def rahao_return(self, line_id: str) -> GraphState:
        return GraphState(RAHAO_STATE_KIND, line_id=line_id)

    def non_lexical(self, previous_line_id: str | None = None) -> GraphState:
        return GraphState("non_lexical", line_id=previous_line_id)

    def silence(self, previous_line_id: str | None = None) -> GraphState:
        return GraphState("silence", line_id=previous_line_id)

    def wait(self) -> GraphState:
        return GraphState("wait")

    def uncertain(self) -> GraphState:
        return GraphState("uncertain")

    def _transition_from_line(
        self,
        current: GraphState,
        candidate: GraphState,
    ) -> TransitionDecision:
        assert current.line_id is not None
        current_index = self._order_by_line_id[current.line_id]

        if candidate.kind in LINE_STATE_KINDS:
            assert candidate.line_id is not None
            candidate_index = self._order_by_line_id[candidate.line_id]
            if candidate.line_id == current.line_id:
                return TransitionDecision(True, 0.0, "same_line")
            if candidate_index == current_index + 1:
                return TransitionDecision(True, 0.0, "next_line")
            return TransitionDecision(False, math.inf, "impossible_line_jump")

        if candidate.kind == PHRASE_STATE_KIND:
            assert candidate.line_id is not None
            candidate_index = self._order_by_line_id[candidate.line_id]
            if candidate.line_id == current.line_id:
                return TransitionDecision(True, 0.1, "repeat_current_phrase")
            if 0 < current_index - candidate_index <= self.backward_phrase_limit:
                return TransitionDecision(True, 1.5, "limited_backward_phrase_repeat")
            return TransitionDecision(False, math.inf, "phrase_repeat_outside_window")

        return TransitionDecision(False, math.inf, "unsupported_line_transition")

    def _transition_from_phrase(
        self,
        current: GraphState,
        candidate: GraphState,
    ) -> TransitionDecision:
        assert current.line_id is not None
        if candidate.kind == PHRASE_STATE_KIND and candidate == current:
            return TransitionDecision(True, 0.2, "same_phrase_repeat")
        if candidate.kind in LINE_STATE_KINDS and candidate.line_id == current.line_id:
            return TransitionDecision(True, 0.1, "phrase_to_containing_line")
        if candidate.kind == RAHAO_STATE_KIND and candidate.line_id in self._refrain_line_ids:
            return TransitionDecision(True, 0.5, "phrase_to_rahao")
        return TransitionDecision(False, math.inf, "unsupported_phrase_transition")

    def _transition_from_interruption(
        self,
        current: GraphState,
        candidate: GraphState,
    ) -> TransitionDecision:
        if candidate.kind == "wait":
            return TransitionDecision(True, 0.0, f"{current.kind}_to_wait")
        if current.line_id and candidate.line_id == current.line_id:
            return TransitionDecision(True, 0.5, f"{current.kind}_to_previous_line")
        if candidate.kind in {"non_lexical", "silence"}:
            return TransitionDecision(True, 0.5, f"{current.kind}_continues")
        return TransitionDecision(False, math.inf, f"{current.kind}_lost_previous_line")

    def _assert_state_line(self, state: GraphState) -> None:
        if state.line_id and state.line_id not in self.by_line_id:
            raise CanonicalGraphError(
                f"Line {state.line_id} is not part of shabad {self.shabad_id}"
            )
        if state.kind == PHRASE_STATE_KIND:
            assert state.line_id is not None
            assert state.word_range is not None
            self._assert_word_range(state.line_id, state.word_range)

    def _assert_word_range(self, line_id: str, word_range: WordRange) -> None:
        line = self.by_line_id[line_id]
        if word_range.end > len(line.word_units):
            raise CanonicalGraphError(
                f"Word range {word_range.start}:{word_range.end} exceeds {line_id}"
            )


class CanonicalGurmukhiIndex:
    def __init__(self, records: Iterable[GurmukhiUnitRecord]) -> None:
        self.records = tuple(records)
        if not self.records:
            raise CanonicalGraphError("Canonical Gurmukhi index requires records")
        self.by_line_id = {record.line_id: record for record in self.records}
        if len(self.by_line_id) != len(self.records):
            raise CanonicalGraphError("Duplicate line_id in canonical Gurmukhi index")
        self._records_by_shabad: dict[str, list[GurmukhiUnitRecord]] = {}
        self._line_lookup: dict[str, list[GurmukhiUnitRecord]] = {}
        self._line_ids_by_first_word: dict[str, list[str]] = {}
        self._line_ids_by_first_unit_id: dict[int, list[str]] = {}

        for record in self.records:
            self._records_by_shabad.setdefault(record.shabad_id, []).append(record)
            self._line_lookup.setdefault(record.normalized_gurmukhi, []).append(record)
            for word in sorted(set(record.word_units)):
                self._line_ids_by_first_word.setdefault(word, []).append(record.line_id)
            for unit_id in sorted(set(record.unit_ids)):
                self._line_ids_by_first_unit_id.setdefault(unit_id, []).append(record.line_id)

        for shabad_records in self._records_by_shabad.values():
            shabad_records.sort(key=lambda record: record.line_order)

    def records_for_shabad(self, shabad_id: str) -> tuple[GurmukhiUnitRecord, ...]:
        try:
            return tuple(self._records_by_shabad[shabad_id])
        except KeyError as exc:
            raise CanonicalGraphError(f"Unknown shabad_id: {shabad_id}") from exc

    def graph_for_shabad(self, shabad_id: str) -> CanonicalShabadGraph:
        return CanonicalShabadGraph(self.records_for_shabad(shabad_id))

    def lookup_line(self, text: str) -> list[LineMatch]:
        normalized = self._normalize_query(text)
        return [
            _line_match(record)
            for record in self._line_lookup.get(normalized, [])
        ]

    def word_range(self, line_id: str, start: int, end: int) -> PhraseMatch:
        record = self._line_by_id(line_id)
        word_range = WordRange(start, end)
        if word_range.end > len(record.word_units):
            raise CanonicalGraphError(
                f"Word range {start}:{end} exceeds line {line_id}"
            )
        phrase = " ".join(record.word_units[start:end])
        return PhraseMatch(
            shabad_id=record.shabad_id,
            line_id=record.line_id,
            line_order=record.line_order,
            word_range=word_range,
            phrase=phrase,
            line_gurmukhi=record.gurmukhi,
        )

    def lookup_phrase(self, text: str) -> list[PhraseMatch]:
        query_words = tokenize_word_units(self._normalize_query(text))
        if not query_words:
            return []
        matches: list[PhraseMatch] = []
        for line_id in self._line_ids_by_first_word.get(query_words[0], []):
            record = self.by_line_id[line_id]
            for start in _matching_starts(record.word_units, query_words):
                matches.append(
                    PhraseMatch(
                        shabad_id=record.shabad_id,
                        line_id=record.line_id,
                        line_order=record.line_order,
                        word_range=WordRange(start, start + len(query_words)),
                        phrase=" ".join(record.word_units[start : start + len(query_words)]),
                        line_gurmukhi=record.gurmukhi,
                    )
                )
        return matches

    def lookup_unit_ids(self, unit_ids: Iterable[int]) -> list[UnitMatch]:
        query_ids = [int(unit_id) for unit_id in unit_ids]
        if not query_ids:
            return []
        matches: list[UnitMatch] = []
        for line_id in self._line_ids_by_first_unit_id.get(query_ids[0], []):
            record = self.by_line_id[line_id]
            for start in _matching_starts(record.unit_ids, query_ids):
                end = start + len(query_ids)
                matches.append(
                    UnitMatch(
                        shabad_id=record.shabad_id,
                        line_id=record.line_id,
                        line_order=record.line_order,
                        unit_start=start,
                        unit_end=end,
                        units=record.akhar_units[start:end],
                        unit_ids=record.unit_ids[start:end],
                        line_gurmukhi=record.gurmukhi,
                    )
                )
        return matches

    def lookup_akhar_units(self, text: str) -> list[UnitMatch]:
        query_units = tokenize_akhar_units(self._normalize_query(text))
        if not query_units:
            return []
        matches: list[UnitMatch] = []
        for record in self.records:
            for start in _matching_starts(record.akhar_units, query_units):
                end = start + len(query_units)
                matches.append(
                    UnitMatch(
                        shabad_id=record.shabad_id,
                        line_id=record.line_id,
                        line_order=record.line_order,
                        unit_start=start,
                        unit_end=end,
                        units=record.akhar_units[start:end],
                        unit_ids=record.unit_ids[start:end],
                        line_gurmukhi=record.gurmukhi,
                    )
                )
        return matches

    def _line_by_id(self, line_id: str) -> GurmukhiUnitRecord:
        try:
            return self.by_line_id[line_id]
        except KeyError as exc:
            raise CanonicalGraphError(f"Unknown line_id: {line_id}") from exc

    def _normalize_query(self, text: str) -> str:
        if any(("A" <= char <= "Z") or ("a" <= char <= "z") for char in text):
            raise CanonicalGraphError("Canonical Gurmukhi queries must use Unicode Gurmukhi")
        normalized = normalize_model_gurmukhi(text)
        if not normalized:
            return ""
        return normalized


def _line_match(record: GurmukhiUnitRecord) -> LineMatch:
    return LineMatch(
        shabad_id=record.shabad_id,
        line_id=record.line_id,
        line_order=record.line_order,
        gurmukhi=record.gurmukhi,
        normalized_gurmukhi=record.normalized_gurmukhi,
    )


def _matching_starts(values: list, query: list) -> list[int]:
    if len(query) > len(values):
        return []
    starts: list[int] = []
    for start in range(0, len(values) - len(query) + 1):
        if values[start : start + len(query)] == query:
            starts.append(start)
    return starts
