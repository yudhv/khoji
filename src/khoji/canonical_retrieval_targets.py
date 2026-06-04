from __future__ import annotations

import random
import re
from dataclasses import dataclass
from typing import Iterable, Sequence

from .canonical_graph import CanonicalGurmukhiIndex
from .gurmukhi_units import GurmukhiUnitRecord, tokenize_akhar_units


DEFAULT_NEARBY_LINE_WINDOW = 1
DEFAULT_PHRASE_WINDOW_SIZES = (3, 4, 5)
DEFAULT_HARD_NEGATIVE_LIMIT = 8
DEFAULT_RANDOM_NEGATIVE_SEED = 0

HARD_NEGATIVE_SAME_SHABAD = "same_shabad"
HARD_NEGATIVE_NEARBY = "nearby"
HARD_NEGATIVE_RAHAO_REFRAIN = "rahao/refrain"
HARD_NEGATIVE_UNIT_OVERLAP_SIMILAR = "unit-overlap/similar"
HARD_NEGATIVE_RANDOM = "random"
HARD_NEGATIVE_CATEGORIES = (
    HARD_NEGATIVE_SAME_SHABAD,
    HARD_NEGATIVE_NEARBY,
    HARD_NEGATIVE_RAHAO_REFRAIN,
    HARD_NEGATIVE_UNIT_OVERLAP_SIMILAR,
    HARD_NEGATIVE_RANDOM,
)

_LATIN_PATTERN = re.compile(r"[A-Za-z]")


class CanonicalRetrievalTargetError(ValueError):
    pass


@dataclass(frozen=True)
class CanonicalPhraseTarget:
    target_id: str
    line_id: str
    shabad_id: str
    line_order: int
    word_start: int
    word_end: int
    normalized_gurmukhi: str
    word_units: tuple[str, ...]
    akhar_units: tuple[str, ...]
    unit_ids: tuple[int, ...]

    @property
    def target_kind(self) -> str:
        return "phrase"

    def to_model_features(self) -> dict:
        return {
            "target_id": self.target_id,
            "target_kind": self.target_kind,
            "line_id": self.line_id,
            "shabad_id": self.shabad_id,
            "line_order": self.line_order,
            "word_start": self.word_start,
            "word_end": self.word_end,
            "normalized_gurmukhi": self.normalized_gurmukhi,
            "word_units": list(self.word_units),
            "akhar_units": list(self.akhar_units),
            "unit_ids": list(self.unit_ids),
        }

    def to_dict(self) -> dict:
        return self.to_model_features()


@dataclass(frozen=True)
class CanonicalLineTarget:
    target_id: str
    line_id: str
    shabad_id: str
    line_order: int
    gurmukhi: str
    normalized_gurmukhi: str
    word_units: tuple[str, ...]
    akhar_units: tuple[str, ...]
    sub_akhar_units: tuple[str, ...]
    unit_ids: tuple[int, ...]
    previous_line_id: str | None
    next_line_id: str | None
    nearby_line_ids: tuple[str, ...]
    is_refrain: bool
    is_rahao_section: bool
    refrain_line_ids: tuple[str, ...]
    phrase_target_ids: tuple[str, ...]

    @property
    def target_kind(self) -> str:
        return "line"

    def to_model_features(self) -> dict:
        return {
            "target_id": self.target_id,
            "target_kind": self.target_kind,
            "line_id": self.line_id,
            "shabad_id": self.shabad_id,
            "line_order": self.line_order,
            "gurmukhi": self.gurmukhi,
            "normalized_gurmukhi": self.normalized_gurmukhi,
            "word_units": list(self.word_units),
            "akhar_units": list(self.akhar_units),
            "sub_akhar_units": list(self.sub_akhar_units),
            "unit_ids": list(self.unit_ids),
        }

    def to_dict(self) -> dict:
        return {
            **self.to_model_features(),
            "previous_line_id": self.previous_line_id,
            "next_line_id": self.next_line_id,
            "nearby_line_ids": list(self.nearby_line_ids),
            "is_refrain": self.is_refrain,
            "is_rahao_section": self.is_rahao_section,
            "refrain_line_ids": list(self.refrain_line_ids),
            "phrase_target_ids": list(self.phrase_target_ids),
        }


@dataclass(frozen=True)
class HardNegativeCandidate:
    line_id: str
    shabad_id: str
    line_order: int
    category: str
    score: float

    def to_dict(self) -> dict:
        return {
            "line_id": self.line_id,
            "shabad_id": self.shabad_id,
            "line_order": self.line_order,
            "category": self.category,
            "score": self.score,
        }


class CanonicalRetrievalTargetTable:
    def __init__(
        self,
        line_targets: Sequence[CanonicalLineTarget],
        phrase_targets: Sequence[CanonicalPhraseTarget],
    ) -> None:
        if not line_targets:
            raise CanonicalRetrievalTargetError(
                "Canonical retrieval target table requires line targets"
            )
        self.line_targets = tuple(line_targets)
        self.phrase_targets = tuple(phrase_targets)
        self.by_line_id = {target.line_id: target for target in self.line_targets}
        if len(self.by_line_id) != len(self.line_targets):
            raise CanonicalRetrievalTargetError("Duplicate line_id in retrieval targets")

        self.phrase_targets_by_line_id: dict[str, tuple[CanonicalPhraseTarget, ...]] = {}
        pending_phrase_targets: dict[str, list[CanonicalPhraseTarget]] = {}
        for target in self.phrase_targets:
            pending_phrase_targets.setdefault(target.line_id, []).append(target)
        self.phrase_targets_by_line_id = {
            line_id: tuple(targets) for line_id, targets in pending_phrase_targets.items()
        }

        self.line_targets_by_shabad_id: dict[str, tuple[CanonicalLineTarget, ...]] = {}
        pending_line_targets: dict[str, list[CanonicalLineTarget]] = {}
        for target in self.line_targets:
            pending_line_targets.setdefault(target.shabad_id, []).append(target)
        self.line_targets_by_shabad_id = {
            shabad_id: tuple(sorted(targets, key=lambda target: target.line_order))
            for shabad_id, targets in pending_line_targets.items()
        }

    def line_target(self, line_id: str) -> CanonicalLineTarget:
        try:
            return self.by_line_id[line_id]
        except KeyError as exc:
            raise CanonicalRetrievalTargetError(f"Unknown line_id: {line_id}") from exc

    def phrase_targets_for_line(self, line_id: str) -> tuple[CanonicalPhraseTarget, ...]:
        if line_id not in self.by_line_id:
            raise CanonicalRetrievalTargetError(f"Unknown line_id: {line_id}")
        return self.phrase_targets_by_line_id.get(line_id, ())

    def hard_negatives(
        self,
        positive_line_id: str,
        *,
        per_category_limit: int = DEFAULT_HARD_NEGATIVE_LIMIT,
        random_limit: int | None = None,
        random_seed: int = DEFAULT_RANDOM_NEGATIVE_SEED,
        exclude_line_ids: Iterable[str] = (),
    ) -> tuple[HardNegativeCandidate, ...]:
        return generate_hard_negative_candidates(
            self,
            positive_line_id,
            per_category_limit=per_category_limit,
            random_limit=random_limit,
            random_seed=random_seed,
            exclude_line_ids=exclude_line_ids,
        )


def build_canonical_retrieval_target_table(
    records: Iterable[GurmukhiUnitRecord],
    *,
    nearby_line_window: int = DEFAULT_NEARBY_LINE_WINDOW,
    phrase_window_sizes: Iterable[int] = DEFAULT_PHRASE_WINDOW_SIZES,
) -> CanonicalRetrievalTargetTable:
    if nearby_line_window < 0:
        raise CanonicalRetrievalTargetError("nearby_line_window must be non-negative")

    phrase_sizes = tuple(sorted({int(size) for size in phrase_window_sizes if int(size) > 0}))
    index = CanonicalGurmukhiIndex(records)
    phrase_targets_by_line_id: dict[str, tuple[CanonicalPhraseTarget, ...]] = {}
    for record in index.records:
        phrase_targets_by_line_id[record.line_id] = tuple(
            _build_phrase_targets(record, phrase_sizes)
        )

    line_targets: list[CanonicalLineTarget] = []
    for shabad_id in _shabad_ids_in_record_order(index.records):
        shabad_records = index.records_for_shabad(shabad_id)
        refrain_line_ids = tuple(
            record.line_id for record in shabad_records if _is_rahao_or_refrain(record)
        )
        for record_index, record in enumerate(shabad_records):
            phrase_target_ids = tuple(
                target.target_id for target in phrase_targets_by_line_id[record.line_id]
            )
            line_targets.append(
                _build_line_target(
                    record,
                    shabad_records=shabad_records,
                    record_index=record_index,
                    nearby_line_window=nearby_line_window,
                    refrain_line_ids=refrain_line_ids,
                    phrase_target_ids=phrase_target_ids,
                )
            )

    phrase_targets = [
        target
        for record in index.records
        for target in phrase_targets_by_line_id.get(record.line_id, ())
    ]
    return CanonicalRetrievalTargetTable(line_targets, phrase_targets)


def generate_hard_negative_candidates(
    table: CanonicalRetrievalTargetTable,
    positive_line_id: str,
    *,
    per_category_limit: int = DEFAULT_HARD_NEGATIVE_LIMIT,
    random_limit: int | None = None,
    random_seed: int = DEFAULT_RANDOM_NEGATIVE_SEED,
    exclude_line_ids: Iterable[str] = (),
) -> tuple[HardNegativeCandidate, ...]:
    if per_category_limit < 0:
        raise CanonicalRetrievalTargetError("per_category_limit must be non-negative")
    if random_limit is not None and random_limit < 0:
        raise CanonicalRetrievalTargetError("random_limit must be non-negative")

    positive = table.line_target(positive_line_id)
    excluded = {positive.line_id, *exclude_line_ids}
    random_limit = per_category_limit if random_limit is None else random_limit

    candidates: list[HardNegativeCandidate] = []
    candidates.extend(
        _category_candidates(
            HARD_NEGATIVE_SAME_SHABAD,
            _same_shabad_targets(table, positive, excluded),
            limit=per_category_limit,
        )
    )
    candidates.extend(
        _category_candidates(
            HARD_NEGATIVE_NEARBY,
            _nearby_targets(table, positive, excluded),
            limit=per_category_limit,
        )
    )
    candidates.extend(
        _category_candidates(
            HARD_NEGATIVE_RAHAO_REFRAIN,
            _rahao_refrain_targets(table, positive, excluded),
            limit=per_category_limit,
        )
    )
    candidates.extend(
        _category_candidates(
            HARD_NEGATIVE_UNIT_OVERLAP_SIMILAR,
            _unit_overlap_targets(table, positive, excluded),
            limit=per_category_limit,
        )
    )
    candidates.extend(
        _category_candidates(
            HARD_NEGATIVE_RANDOM,
            _random_targets(table, excluded, random_seed=random_seed),
            limit=random_limit,
        )
    )
    return tuple(candidates)


def _build_line_target(
    record: GurmukhiUnitRecord,
    *,
    shabad_records: Sequence[GurmukhiUnitRecord],
    record_index: int,
    nearby_line_window: int,
    refrain_line_ids: tuple[str, ...],
    phrase_target_ids: tuple[str, ...],
) -> CanonicalLineTarget:
    _assert_no_latin_model_text(record)
    nearby_line_ids = tuple(
        candidate.line_id
        for index, candidate in enumerate(shabad_records)
        if index != record_index and abs(index - record_index) <= nearby_line_window
    )
    previous_line_id = (
        shabad_records[record_index - 1].line_id if record_index > 0 else None
    )
    next_line_id = (
        shabad_records[record_index + 1].line_id
        if record_index + 1 < len(shabad_records)
        else None
    )
    return CanonicalLineTarget(
        target_id=record.line_id,
        line_id=record.line_id,
        shabad_id=record.shabad_id,
        line_order=record.line_order,
        gurmukhi=record.gurmukhi,
        normalized_gurmukhi=record.normalized_gurmukhi,
        word_units=tuple(record.word_units),
        akhar_units=tuple(record.akhar_units),
        sub_akhar_units=tuple(record.sub_akhar_units),
        unit_ids=tuple(record.unit_ids),
        previous_line_id=previous_line_id,
        next_line_id=next_line_id,
        nearby_line_ids=nearby_line_ids,
        is_refrain=record.is_refrain,
        is_rahao_section=_is_rahao_section(record),
        refrain_line_ids=refrain_line_ids,
        phrase_target_ids=phrase_target_ids,
    )


def _build_phrase_targets(
    record: GurmukhiUnitRecord,
    phrase_window_sizes: Sequence[int],
) -> list[CanonicalPhraseTarget]:
    if not phrase_window_sizes:
        return []

    targets: list[CanonicalPhraseTarget] = []
    word_akhar_lengths = [len(tokenize_akhar_units(word)) for word in record.word_units]
    akhar_starts = _prefix_sums(word_akhar_lengths)

    for window_size in phrase_window_sizes:
        if window_size >= len(record.word_units):
            continue
        for word_start in range(0, len(record.word_units) - window_size + 1):
            word_end = word_start + window_size
            akhar_start = akhar_starts[word_start]
            akhar_end = akhar_starts[word_end]
            word_units = tuple(record.word_units[word_start:word_end])
            targets.append(
                CanonicalPhraseTarget(
                    target_id=f"{record.line_id}:w{word_start}-{word_end}",
                    line_id=record.line_id,
                    shabad_id=record.shabad_id,
                    line_order=record.line_order,
                    word_start=word_start,
                    word_end=word_end,
                    normalized_gurmukhi=" ".join(word_units),
                    word_units=word_units,
                    akhar_units=tuple(record.akhar_units[akhar_start:akhar_end]),
                    unit_ids=tuple(record.unit_ids[akhar_start:akhar_end]),
                )
            )
    return targets


def _same_shabad_targets(
    table: CanonicalRetrievalTargetTable,
    positive: CanonicalLineTarget,
    excluded: set[str],
) -> list[tuple[CanonicalLineTarget, float]]:
    return [
        (target, 1.0)
        for target in table.line_targets_by_shabad_id[positive.shabad_id]
        if target.line_id not in excluded
    ]


def _nearby_targets(
    table: CanonicalRetrievalTargetTable,
    positive: CanonicalLineTarget,
    excluded: set[str],
) -> list[tuple[CanonicalLineTarget, float]]:
    targets: list[tuple[CanonicalLineTarget, float]] = []
    for line_id in positive.nearby_line_ids:
        if line_id in excluded:
            continue
        target = table.line_target(line_id)
        distance = abs(target.line_order - positive.line_order)
        score = 1.0 / max(distance, 1)
        targets.append((target, score))
    return sorted(targets, key=lambda item: (-item[1], item[0].line_order))


def _rahao_refrain_targets(
    table: CanonicalRetrievalTargetTable,
    positive: CanonicalLineTarget,
    excluded: set[str],
) -> list[tuple[CanonicalLineTarget, float]]:
    targets = [
        target
        for target in table.line_targets
        if target.line_id not in excluded and (target.is_refrain or target.is_rahao_section)
    ]
    return [
        (target, 1.0 if target.shabad_id == positive.shabad_id else 0.5)
        for target in sorted(
            targets,
            key=lambda target: (
                target.shabad_id != positive.shabad_id,
                target.shabad_id,
                target.line_order,
            ),
        )
    ]


def _unit_overlap_targets(
    table: CanonicalRetrievalTargetTable,
    positive: CanonicalLineTarget,
    excluded: set[str],
) -> list[tuple[CanonicalLineTarget, float]]:
    positive_units = set(positive.unit_ids)
    positive_first_word = positive.word_units[0] if positive.word_units else ""
    scored: list[tuple[CanonicalLineTarget, float]] = []
    for target in table.line_targets:
        if target.line_id in excluded:
            continue
        target_units = set(target.unit_ids)
        score = _jaccard(positive_units, target_units)
        if positive_first_word and target.word_units and target.word_units[0] == positive_first_word:
            score += 0.25
        if score > 0:
            scored.append((target, score))
    return sorted(
        scored,
        key=lambda item: (
            -item[1],
            item[0].shabad_id != positive.shabad_id,
            item[0].shabad_id,
            item[0].line_order,
        ),
    )


def _random_targets(
    table: CanonicalRetrievalTargetTable,
    excluded: set[str],
    *,
    random_seed: int,
) -> list[tuple[CanonicalLineTarget, float]]:
    targets = [target for target in table.line_targets if target.line_id not in excluded]
    rng = random.Random(random_seed)
    rng.shuffle(targets)
    return [(target, 0.0) for target in targets]


def _category_candidates(
    category: str,
    targets: Sequence[tuple[CanonicalLineTarget, float]],
    *,
    limit: int,
) -> list[HardNegativeCandidate]:
    if limit == 0:
        return []
    candidates: list[HardNegativeCandidate] = []
    seen_line_ids: set[str] = set()
    for target, score in targets:
        if target.line_id in seen_line_ids:
            continue
        candidates.append(
            HardNegativeCandidate(
                line_id=target.line_id,
                shabad_id=target.shabad_id,
                line_order=target.line_order,
                category=category,
                score=score,
            )
        )
        seen_line_ids.add(target.line_id)
        if len(candidates) >= limit:
            break
    return candidates


def _is_rahao_or_refrain(record: GurmukhiUnitRecord) -> bool:
    return record.is_refrain or _is_rahao_section(record)


def _is_rahao_section(record: GurmukhiUnitRecord) -> bool:
    return record.section.casefold() == "rahao"


def _jaccard(left: set[int], right: set[int]) -> float:
    if not left or not right:
        return 0.0
    return len(left & right) / len(left | right)


def _prefix_sums(values: Sequence[int]) -> list[int]:
    totals = [0]
    for value in values:
        totals.append(totals[-1] + value)
    return totals


def _shabad_ids_in_record_order(
    records: Sequence[GurmukhiUnitRecord],
) -> tuple[str, ...]:
    shabad_ids: list[str] = []
    seen: set[str] = set()
    for record in records:
        if record.shabad_id in seen:
            continue
        shabad_ids.append(record.shabad_id)
        seen.add(record.shabad_id)
    return tuple(shabad_ids)


def _assert_no_latin_model_text(record: GurmukhiUnitRecord) -> None:
    checks = [
        record.gurmukhi,
        record.normalized_gurmukhi,
        *record.word_units,
        *record.akhar_units,
        *record.sub_akhar_units,
    ]
    if any(_LATIN_PATTERN.search(value) for value in checks):
        raise CanonicalRetrievalTargetError(
            f"Canonical retrieval target contains Latin model text: {record.line_id}"
        )
