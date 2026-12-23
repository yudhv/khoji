#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
from collections import Counter
from pathlib import Path

from khoji.gurmukhi_units import (
    compile_gurmukhi_unit_records,
    write_gurmukhi_unit_records,
)
from khoji.shabados import (
    ShabadOsError,
    export_shabads_jsonl,
    inspect_shabados_v4,
    load_shabados_v4,
)


DEFAULT_DB = Path("data/shabados/database.sqlite")
DEFAULT_CORPUS = Path("data/shabados/all_canonical.jsonl")
DEFAULT_UNITS = Path("data/derived/all_canonical_gurmukhi_units.jsonl")
DEFAULT_MANIFEST = Path("data/derived/all_canonical_gurmukhi_units.manifest.json")


def main() -> int:
    parser = argparse.ArgumentParser(
        description=(
            "Export every Shabad OS source that has shabads and compile one "
            "collision-safe canonical Gurmukhi unit index."
        )
    )
    parser.add_argument("--db", type=Path, default=DEFAULT_DB)
    parser.add_argument("--corpus", type=Path, default=DEFAULT_CORPUS)
    parser.add_argument("--units", type=Path, default=DEFAULT_UNITS)
    parser.add_argument("--manifest", type=Path, default=DEFAULT_MANIFEST)
    parser.add_argument(
        "--source",
        action="append",
        dest="sources",
        help="Include only this exact Shabad OS English source name; repeatable.",
    )
    args = parser.parse_args()

    source_rows = inspect_shabados_v4(args.db)["sources"]
    requested = set(args.sources or ())
    if requested:
        known = {str(row["name_english"]) for row in source_rows}
        unknown = sorted(requested - known)
        if unknown:
            raise SystemExit("Unknown source(s): " + ", ".join(unknown))

    shabads = []
    included = []
    skipped = []
    for source_row in source_rows:
        source_name = str(source_row["name_english"])
        if requested and source_name not in requested:
            continue
        try:
            source_shabads = load_shabados_v4(
                args.db,
                source_name=source_name,
                translation_sources=(),
            )
        except ShabadOsError as exc:
            if "No shabads found" not in str(exc):
                raise
            skipped.append(
                {
                    "source_id": int(source_row["id"]),
                    "source_name": source_name,
                    "reason": "no_shabads_in_v4_shabads_table",
                }
            )
            continue
        shabads.extend(source_shabads)
        included.append(
            {
                "source_id": int(source_row["id"]),
                "source_name": source_name,
                "shabad_count": len(source_shabads),
                "line_count": sum(len(shabad.lines) for shabad in source_shabads),
            }
        )

    shabad_ids = [shabad.shabad_id for shabad in shabads]
    if len(shabad_ids) != len(set(shabad_ids)):
        duplicates = Counter(shabad_ids)
        repeated = sorted(key for key, count in duplicates.items() if count > 1)
        raise RuntimeError(
            "Combined source export produced duplicate shabad IDs: "
            + ", ".join(repeated[:20])
        )

    export_shabads_jsonl(shabads, args.corpus)
    records = compile_gurmukhi_unit_records(shabads)
    write_gurmukhi_unit_records(records, args.units)
    payload = {
        "database": str(args.db),
        "corpus": str(args.corpus),
        "units": str(args.units),
        "source_count": len(included),
        "shabad_count": len(shabads),
        "line_count": len(records),
        "included_sources": included,
        "skipped_sources": skipped,
    }
    args.manifest.parent.mkdir(parents=True, exist_ok=True)
    args.manifest.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    print(json.dumps(payload, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
