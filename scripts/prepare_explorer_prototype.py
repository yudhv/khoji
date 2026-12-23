"""Read-only prototype assets: actual audio envelopes and label-free acoustic PCA.

Run: PYTHONPATH=src .venv/bin/python scripts/prepare_explorer_prototype.py
Nothing in the source repair run or the human audit is modified.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import re

import numpy as np

from khoji import audio_features
from khoji.label_repair_review import DEFAULT_REPAIR_ROOT, REPO_ROOT, review_state


def prepare(run_id: str, output_root: Path) -> dict:
    if not re.fullmatch(r"[A-Za-z0-9_-]+", run_id):
        raise ValueError("Invalid run ID")
    state = review_state(run_id=run_id)
    signature = {
        "manifest_sha256": state["summary"]["repair_windows_sha256"],
        "feature_code_sha256": hashlib.sha256(Path(audio_features.__file__).read_bytes()).hexdigest(),
        "builder_sha256": hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
    }
    output = output_root / f"{run_id}.json"
    if output.exists():
        cached = json.loads(output.read_text())
        if cached.get("signature") == signature:
            print(f"Using existing prototype assets: {output}", flush=True)
            return cached
    rows, vectors = [], []
    for index, window in enumerate(state["windows"]):
        path = Path(window["clip_path"]).resolve()
        if not path.is_relative_to(REPO_ROOT / "data"):
            raise ValueError("Audio must be inside repository data")
        if hashlib.sha256(path.read_bytes()).hexdigest() != window["audio_sha256"]:
            raise ValueError(f"Changed source audio: {window['window_id']}")
        samples, sample_rate = audio_features.decode_audio(path, np=np)
        if not samples.size or not np.isfinite(samples).all():
            raise ValueError(f"Invalid decoded audio: {path}")
        vectors.append(audio_features.log_mel_summary_features_from_samples(samples, sample_rate, np=np))
        blocks = np.array_split(samples, min(360, len(samples)))
        rows.append({
            "window_id": window["window_id"],
            "audio_sha256": window["audio_sha256"],
            "duration": round(len(samples) / sample_rate, 6),
            "waveform": [[round(float(b.min()), 5), round(float(b.max()), 5)] for b in blocks],
        })
        print(f"Audio features {index + 1}/{len(state['windows'])}", flush=True)
    features = np.asarray(vectors, dtype=float)
    if len(features) < 2 or not np.isfinite(features).all():
        raise ValueError("At least two finite audio feature vectors required")
    scale = features.std(axis=0)
    standardized = (features - features.mean(axis=0)) / np.where(scale > 1e-8, scale, 1.0)
    u, singular, _ = np.linalg.svd(standardized, full_matrices=False)
    points = u[:, :2] * singular[:2]
    variance = singular[:2] ** 2 / max(float(np.sum(singular ** 2)), 1e-12)
    distances = np.linalg.norm(standardized[:, None, :] - standardized[None, :, :], axis=2)
    np.fill_diagonal(distances, np.inf)
    for index, row in enumerate(rows):
        row["point"] = points[index].round(6).tolist()
        row["neighbors"] = [rows[int(j)]["window_id"] for j in np.argsort(distances[index])[:5]]
    result = {
        "run_id": run_id, "signature": signature,
        "method": "Standardized log-mel summary features; two-component PCA",
        "feature_dimensions": features.shape[1],
        "explained_variance_ratio": variance.round(6).tolist(),
        "uses_canonical_labels": False, "is_learned_embedding": False,
        "windows": rows,
    }
    output_root.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(result, ensure_ascii=False, allow_nan=False) + "\n")
    manifest = DEFAULT_REPAIR_ROOT / run_id / "repair_windows.jsonl"
    if hashlib.sha256(manifest.read_bytes()).hexdigest() != signature["manifest_sha256"]:
        raise ValueError("Repair manifest changed during preparation")
    print(f"Prepared {len(rows)} windows: {output}", flush=True)
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run", default="cached_pilot_20261012")
    args = parser.parse_args()
    prepare(args.run, REPO_ROOT / "web" / "explorer-cache")
