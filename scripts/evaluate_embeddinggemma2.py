#!/usr/bin/env python3
"""Frozen audio-to-Gurmukhi retrieval; never writes source labels or trains weights."""
from __future__ import annotations

import argparse
from collections import Counter, defaultdict
import hashlib
import importlib.metadata
import json
from pathlib import Path
import random
import time

from khoji.audio_features import decode_audio
from khoji.canonical_retrieval_manifest import build_retrieval_evaluation_manifest, load_split_ids


MODEL_ID = "google/embeddinggemma-2"
REVISION = "914f7f89142e33e77833254d9c9b90c3cef7303b"
LOCAL_RECORDINGS = ("kahe_re_ban_full_001", "salok_mahalla_nauvan_20260529_234142")


def sha256(path):
    digest = hashlib.sha256()
    with Path(path).open("rb") as source:
        for chunk in iter(lambda: source.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def write_json(path, payload):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n")
    temporary.replace(path)


def load_targets(path):
    targets = [json.loads(row) for row in Path(path).read_text().splitlines() if row]
    if len({row["line_id"] for row in targets}) != len(targets):
        raise ValueError("Duplicate canonical line IDs")
    for row in targets:
        text = row["normalized_gurmukhi"]
        if not text.strip() or any("a" <= char.lower() <= "z" for char in text):
            raise ValueError(f"Invalid model-facing Gurmukhi: {row['line_id']}")
    return targets


def select_examples(manifest, split_file, silver_limit):
    data = build_retrieval_evaluation_manifest(manifest, require_video_id=False)
    local = [row for row in data.examples if row.recording_id in LOCAL_RECORDINGS]
    heldout = load_split_ids(split_file)["test"]
    silver = [row for row in data.examples if row.recording_id in heldout]
    random.Random(20261008).shuffle(silver)
    # Prefer different lines for the small pilot, without looking at model scores.
    selected, seen = [], set()
    for row in silver:
        if row.line_id not in seen:
            selected.append(row)
            seen.add(row.line_id)
        if len(selected) >= silver_limit:
            break
    if silver_limit == 0:
        selected = []
    output = []
    for row in local + selected:
        item = row.to_dict()
        item["label_tier"] = "manual_local" if row.recording_id in LOCAL_RECORDINGS else "silver_caption"
        if not Path(row.audio_path).is_file():
            raise FileNotFoundError(row.audio_path)
        if not (0 < row.duration_s <= 320):
            raise ValueError(f"Unsupported duration for {row.example_id}: {row.duration_s}")
        output.append(item)
    return output, data.coverage_counts


def rank_prediction(scores, targets, expected, np):
    order = np.argsort(-scores, kind="stable")
    lines = [targets[int(i)] for i in order]
    top = lines[0]
    payload = {
        "top_lines": [
            {"line_id": row["line_id"], "shabad_id": row["shabad_id"],
             "gurmukhi": row["normalized_gurmukhi"], "similarity": float(scores[int(i)])}
            for i, row in zip(order[:5], lines[:5])
        ],
        "top1_similarity": float(scores[order[0]]),
        "top1_top2_margin": float(scores[order[0]] - scores[order[1]]) if len(order) > 1 else None,
    }
    shabads = list(dict.fromkeys(row["shabad_id"] for row in lines))
    payload["top_shabads"] = shabads[:5]
    if not expected:
        return payload
    line_id, shabad_id = expected["line_id"], expected["shabad_id"]
    gold = next(row for row in targets if row["line_id"] == line_id)
    line_rank = next(i + 1 for i, row in enumerate(lines) if row["line_id"] == line_id)
    equivalent_rank = next(i + 1 for i, row in enumerate(lines)
                           if row["normalized_gurmukhi"] == gold["normalized_gurmukhi"])
    local = [row for row in lines if row["shabad_id"] == shabad_id]
    local_rank = next(i + 1 for i, row in enumerate(local) if row["line_id"] == line_id)
    payload.update({
        "expected_gurmukhi": gold["normalized_gurmukhi"],
        "line_rank": line_rank,
        "text_equivalent_rank": equivalent_rank,
        "shabad_rank": shabads.index(shabad_id) + 1,
        "known_shabad_line_rank": local_rank,
        "known_shabad_candidate_count": len(local),
        "known_shabad_top_line_id": local[0]["line_id"],
        "predicted_shabad_correct": top["shabad_id"] == shabad_id,
    })
    return payload


def summarize(predictions, np):
    groups = defaultdict(list)
    for row in predictions:
        if "line_rank" in row:
            groups[row["label_tier"]].append(row)
            groups[row["recording_id"]].append(row)
    metrics = {}
    for name, rows in groups.items():
        metrics[name] = {
            "n": len(rows), "recordings": len({r["recording_id"] for r in rows}),
            "unique_lines": len({r["line_id"] for r in rows}),
            "line_top1": sum(r["line_rank"] == 1 for r in rows) / len(rows),
            "line_top3": sum(r["line_rank"] <= 3 for r in rows) / len(rows),
            "line_top5": sum(r["line_rank"] <= 5 for r in rows) / len(rows),
            "text_equivalent_top1": sum(r["text_equivalent_rank"] == 1 for r in rows) / len(rows),
            "shabad_top1": sum(r["shabad_rank"] == 1 for r in rows) / len(rows),
            "shabad_top5": sum(r["shabad_rank"] <= 5 for r in rows) / len(rows),
            "known_shabad_line_top1": sum(r["known_shabad_line_rank"] == 1 for r in rows) / len(rows),
            "known_shabad_line_top3": sum(r["known_shabad_line_rank"] <= 3 for r in rows) / len(rows),
            "median_line_rank": float(np.median([r["line_rank"] for r in rows])),
            "audio_embedding_p50_s": float(np.median([r["embedding_s"] for r in rows])),
            "audio_embedding_p95_s": float(np.percentile([r["embedding_s"] for r in rows], 95)),
        }
    return metrics


def historical_comparison(predictions, baseline_path):
    if not Path(baseline_path).is_file():
        return None
    previous = json.loads(Path(baseline_path).read_text())
    current = {row["example_id"]: row for row in predictions if row.get("recording_id") == LOCAL_RECORDINGS[0]}
    pairs = []
    for row in previous["windows"]:
        now = current.get(row["expected_segment_id"])
        if now and now["line_id"] == row["expected_line_id"] and abs(now["start_s"] - row["start_s"]) < .001 and abs(now["duration_s"] - row["duration_s"]) < .001:
            pairs.append((now, row))
    if not pairs:
        return None
    return {
        "source": str(baseline_path), "source_sha256": sha256(baseline_path),
        "note": "Historical SURT results on identical Kahe spans; not rerun, runtime/corpus configuration may differ.",
        "n_matched": len(pairs),
        "surt_line_top1": sum(old["normal_correct"] for _, old in pairs) / len(pairs),
        "embeddinggemma_line_top1": sum(new["line_rank"] == 1 for new, _ in pairs) / len(pairs),
        "surt_known_shabad_top1": sum(old["known_shabad_correct"] for _, old in pairs) / len(pairs),
        "embeddinggemma_known_shabad_top1": sum(new["known_shabad_line_rank"] == 1 for new, _ in pairs) / len(pairs),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--units", type=Path, default=Path("data/derived/sggs_gurmukhi_units.jsonl"))
    parser.add_argument("--recordings", type=Path, default=Path("data/phase1/recordings/manifest.jsonl"))
    parser.add_argument("--split", type=Path, default=Path("data/phase1/splits/hf_canonical_video_split.json"))
    parser.add_argument("--output", type=Path, default=Path("data/phase1/eval/embeddinggemma2"))
    parser.add_argument("--device", default="mps", choices=("mps", "cpu"))
    parser.add_argument("--dtype", default="bfloat16", choices=("bfloat16", "float32"))
    parser.add_argument("--batch-size", type=int, default=32)
    parser.add_argument("--silver-limit", type=int, default=40)
    parser.add_argument("--smoke", action="store_true")
    args = parser.parse_args()
    if args.silver_limit < 0 or args.batch_size <= 0:
        parser.error("silver-limit must be nonnegative and batch-size must be positive")
    import numpy as np
    import torch
    from sentence_transformers import SentenceTransformer

    started = time.perf_counter()
    targets = load_targets(args.units)
    examples, coverage = select_examples(args.recordings, args.split, args.silver_limit)
    if args.smoke:
        targets = [row for row in targets if row["shabad_id"] == "SGGS:DSB"] + targets[:24]
        examples = examples[:2]
    target_ids = {row["line_id"] for row in targets}
    for example in examples:
        if example["line_id"] not in target_ids:
            raise ValueError(f"Label absent from canonical corpus: {example['line_id']}")
    input_hashes = {path: sha256(path) for path in sorted(
        {e[field] for e in examples for field in ("audio_path", "label_path")}
    )}
    for example in examples:
        example["audio_sha256"] = input_hashes[example["audio_path"]]
    args.output.mkdir(parents=True, exist_ok=True)
    config = {
        "model": MODEL_ID, "revision": REVISION, "prompt": "", "vision_enabled": False,
        "dtype": args.dtype, "device": args.device, "batch_size": args.batch_size,
        "canonical_sha256": sha256(args.units), "targets": len(targets), "smoke": args.smoke,
        "packages": {name: importlib.metadata.version(name) for name in ("torch", "transformers", "sentence-transformers", "numpy")},
        "audio_sample_rate": 16000, "audio_truncation": False,
        "text_field": "normalized_gurmukhi", "trained": False,
    }
    write_json(args.output / "manifest.json", {"config": config, "examples": examples,
                                              "coverage": coverage, "input_sha256": input_hashes})
    print(json.dumps({"stage": "load_model", "config": config}, ensure_ascii=False), flush=True)
    model = SentenceTransformer(
        MODEL_ID, revision=REVISION, device=args.device,
        config_kwargs={"vision_config": None},
        model_kwargs={"dtype": getattr(torch, args.dtype), "attn_implementation": "sdpa"},
    )
    model.eval()
    model.default_prompt_name = None
    model.prompts = {}
    processing = {"audio": {"truncation": False}, "text": {"truncation": False}}
    # The upstream feature extractor otherwise silently truncates after 30 seconds.
    check = model.preprocess([{"audio": np.zeros(35 * 16000, dtype=np.float32)}],
                             processing_kwargs=processing)
    frames = int(check["input_features_mask"].sum())
    if not 3490 <= frames <= 3505:
        raise ValueError(f"35-second audio input was truncated: {frames} frames")
    print(json.dumps({"stage": "audio_length_check", "seconds": 35, "frames": frames,
                      "loaded_parameters": sum(p.numel() for p in model.parameters())}), flush=True)
    del check

    def encode(inputs, batch_size=1):
        with torch.inference_mode():
            vectors = model.encode(inputs, prompt="", batch_size=batch_size,
                                   normalize_embeddings=True, convert_to_numpy=True,
                                   show_progress_bar=False, processing_kwargs=processing)
        vectors = np.asarray(vectors, dtype=np.float32).reshape(-1, 768)
        if not np.isfinite(vectors).all() or not np.allclose(np.linalg.norm(vectors, axis=1), 1, atol=.02):
            raise ValueError("Non-finite or non-unit model embeddings")
        return vectors / np.linalg.norm(vectors, axis=1, keepdims=True)

    # Encode unique text once, retaining every canonical occurrence for scoring.
    texts = list(dict.fromkeys(row["normalized_gurmukhi"] for row in targets))
    text_index = {text: i for i, text in enumerate(texts)}
    signature = hashlib.sha256(json.dumps(config, sort_keys=True).encode()).hexdigest()[:20]
    cache = args.output / "cache" / signature
    cache.mkdir(parents=True, exist_ok=True)
    chunks = []
    for start in range(0, len(texts), 512):
        path = cache / f"text_{start:06d}.npy"
        then = time.perf_counter()
        if path.exists():
            vector = np.load(path, allow_pickle=False)
        else:
            vector = encode(texts[start:start + 512], args.batch_size)
            np.save(path, vector, allow_pickle=False)
        if vector.shape != (len(texts[start:start + 512]), 768):
            raise ValueError(f"Invalid cache shape: {path}")
        chunks.append(vector)
        print(json.dumps({"stage": "text", "done": min(start + 512, len(texts)), "total": len(texts), "seconds": round(time.perf_counter() - then, 2)}), flush=True)
    unique_matrix = np.vstack(chunks)
    matrix = unique_matrix[[text_index[row["normalized_gurmukhi"]] for row in targets]]
    predictions = []
    for i, example in enumerate(examples):
        then = time.perf_counter()
        audio, _ = decode_audio(example["audio_path"], start_s=example["start_s"], end_s=example["end_s"], np=np)
        decode_s = time.perf_counter() - then
        if abs(len(audio) / 16000 - example["duration_s"]) > .1:
            raise ValueError(f"Unexpected decoded duration: {example['example_id']}")
        then = time.perf_counter()
        vector = encode({"audio": audio.copy()})[0]
        embedding_s = time.perf_counter() - then
        then = time.perf_counter()
        ranked = rank_prediction(matrix @ vector, targets, example, np)
        result = {**example, **ranked, "decode_s": decode_s, "embedding_s": embedding_s,
                  "ranking_s": time.perf_counter() - then}
        predictions.append(result)
        np.save(cache / f"audio_{i:04d}.npy", vector, allow_pickle=False)
        write_json(args.output / "predictions.json", predictions)
        print(json.dumps({"stage": "audio", "done": i + 1, "total": len(examples),
                          "id": example["example_id"], "line_rank": ranked["line_rank"],
                          "known_rank": ranked["known_shabad_line_rank"], "seconds": round(embedding_s, 2)}), flush=True)
    controls = []
    for name, audio in [("synthetic_silence", np.zeros(5 * 16000, dtype=np.float32)),
                        ("synthetic_noise", np.random.default_rng(0).normal(0, .03, 5 * 16000).astype(np.float32))]:
        vector = encode({"audio": audio})[0]
        controls.append({"name": name, **rank_prediction(matrix @ vector, targets, None, np)})
    report = {
        "config": config, "selection_coverage": coverage,
        "metrics": summarize(predictions, np), "synthetic_controls": controls,
        "historical_surt_comparison": historical_comparison(predictions, "data/phase1/eval/kahe_oracle_spans_surt.json"),
        "elapsed_s": time.perf_counter() - started,
        "limitations": [
            "Offline oracle label spans, not streaming or boundary detection.",
            "Manual-local labels are existing user labeling, not independently re-audited in this run.",
            "Silver-caption scores measure agreement with imperfect caption-derived labels.",
            "Full canonical lines only; no phrase-vector index in this first experiment.",
            "Cosine similarities are not calibrated probabilities; no acceptance threshold tuned on this evaluation.",
            "Synthetic controls are diagnostics, not a real unknown-audio false-acceptance benchmark.",
            "Zero-shot means no Khoji fine-tuning; base-model pretraining overlap is unknown.",
        ],
    }
    write_json(args.output / "report.json", report)
    print(json.dumps(report, ensure_ascii=False, indent=2), flush=True)


if __name__ == "__main__":
    main()
