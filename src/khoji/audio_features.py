from __future__ import annotations

import json
import math
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Iterable, Protocol


DEFAULT_SAMPLE_RATE = 16_000
DEFAULT_FRAME_LENGTH = 400
DEFAULT_HOP_LENGTH = 160
DEFAULT_N_FFT = 512
DEFAULT_N_MELS = 40
LOG_MEL_SUMMARY_FEATURE_DIM = DEFAULT_N_MELS * 4 + 7
LOG_MEL_SUMMARY_CACHE_NAMESPACE = "logmel-summary-v1"


@dataclass(frozen=True)
class AudioSpan:
    audio_path: str | Path
    start_s: float = 0.0
    end_s: float | None = None
    span_id: str = ""
    shabad_id: str = ""
    line_id: str = ""
    cache_extra: str = ""


class AudioFeatureExtractor(Protocol):
    cache_namespace: str

    def cache_key(self, span: object) -> str:
        ...

    def extract_span(self, span: object) -> Any:
        ...


class LogMelSummaryFeatureExtractor:
    cache_namespace = LOG_MEL_SUMMARY_CACHE_NAMESPACE

    def __init__(
        self,
        *,
        sample_rate: int = DEFAULT_SAMPLE_RATE,
        frame_length: int = DEFAULT_FRAME_LENGTH,
        hop_length: int = DEFAULT_HOP_LENGTH,
        n_fft: int = DEFAULT_N_FFT,
        n_mels: int = DEFAULT_N_MELS,
        ffmpeg_path: str = "ffmpeg",
        np: Any | None = None,
    ) -> None:
        self.sample_rate = sample_rate
        self.frame_length = frame_length
        self.hop_length = hop_length
        self.n_fft = n_fft
        self.n_mels = n_mels
        self.ffmpeg_path = ffmpeg_path
        self._np = np
        self.cache_namespace = (
            f"{LOG_MEL_SUMMARY_CACHE_NAMESPACE}:"
            f"sr={sample_rate}:frame={frame_length}:hop={hop_length}:"
            f"fft={n_fft}:mels={n_mels}"
        )

    @property
    def feature_dim(self) -> int:
        return self.n_mels * 4 + 7

    def cache_key(self, span: object) -> str:
        return feature_cache_key(span, namespace=self.cache_namespace)

    def extract_span(self, span: object) -> Any:
        audio_path, start_s, end_s = _span_audio_fields(span)
        return self.extract(audio_path, start_s=start_s, end_s=end_s)

    def extract(
        self,
        audio_path: str | Path,
        *,
        start_s: float = 0.0,
        end_s: float | None = None,
    ) -> Any:
        np = self._numpy()
        samples, sample_rate = decode_audio(
            audio_path,
            start_s=start_s,
            end_s=end_s,
            sample_rate=self.sample_rate,
            ffmpeg_path=self.ffmpeg_path,
            np=np,
        )
        if samples.size == 0:
            raise RuntimeError(f"No decoded samples: {audio_path}")
        return log_mel_summary_features_from_samples(
            samples,
            sample_rate,
            frame_length=self.frame_length,
            hop_length=self.hop_length,
            n_fft=self.n_fft,
            n_mels=self.n_mels,
            np=np,
        )

    def _numpy(self) -> Any:
        if self._np is None:
            self._np = _numpy()
        return self._np


def feature_matrix(
    spans: Iterable[object],
    *,
    extractor: AudioFeatureExtractor | None = None,
    cache_path: str | Path | None = None,
    refresh_cache: bool = False,
    np: Any | None = None,
    progress: Callable[[int, int, object], None] | None = None,
) -> Any:
    span_list = list(spans)
    np_module = np if np is not None else _numpy()
    extractor = extractor or LogMelSummaryFeatureExtractor(np=np_module)
    cache_keys = [extractor.cache_key(span) for span in span_list]
    cache_file = Path(cache_path) if cache_path is not None else None

    if cache_file is not None and cache_file.exists() and not refresh_cache:
        with np_module.load(cache_file, allow_pickle=True) as cached:
            cache_key_field = _cache_key_field(cached.files)
            if cache_key_field is not None:
                cached_keys = [str(value) for value in cached[cache_key_field]]
            else:
                cached_keys = []
            if cached_keys == cache_keys and "features" in cached.files:
                return cached["features"].copy()

    rows = []
    total = len(span_list)
    for index, span in enumerate(span_list, 1):
        if progress is not None:
            progress(index, total, span)
        rows.append(extractor.extract_span(span))
    if rows:
        features = np_module.vstack(rows)
    else:
        feature_dim = int(getattr(extractor, "feature_dim", 0))
        features = np_module.empty((0, feature_dim), dtype=np_module.float64)

    if cache_file is not None:
        cache_file.parent.mkdir(parents=True, exist_ok=True)
        np_module.savez_compressed(
            cache_file,
            feature_cache_keys=np_module.array(cache_keys, dtype=str),
            features=features,
        )
    return features


def feature_cache_key(
    span_or_audio_path: object,
    *,
    start_s: float | None = None,
    end_s: float | None = None,
    namespace: str = "audio-features-v1",
    cache_extra: str | None = None,
) -> str:
    audio_path, span_start_s, span_end_s = _span_audio_fields(
        span_or_audio_path,
        start_s=start_s,
        end_s=end_s,
    )
    payload = {
        "namespace": namespace,
        "span_id": _first_attr(span_or_audio_path, "span_id", "example_id", default=""),
        "audio_path": str(audio_path),
        "start_s": _format_seconds(span_start_s),
        "end_s": _format_optional_seconds(span_end_s),
        "shabad_id": str(getattr(span_or_audio_path, "shabad_id", "")),
        "line_id": str(getattr(span_or_audio_path, "line_id", "")),
        "cache_extra": cache_extra
        if cache_extra is not None
        else str(getattr(span_or_audio_path, "cache_extra", "")),
    }
    return json.dumps(payload, sort_keys=True, separators=(",", ":"))


def decode_audio(
    audio_path: str | Path,
    *,
    start_s: float = 0.0,
    end_s: float | None = None,
    sample_rate: int = DEFAULT_SAMPLE_RATE,
    ffmpeg_path: str = "ffmpeg",
    np: Any | None = None,
) -> tuple[Any, int]:
    np_module = np if np is not None else _numpy()
    start = max(0.0, float(start_s))
    command = [
        ffmpeg_path,
        "-hide_banner",
        "-loglevel",
        "error",
        "-ss",
        f"{start:.3f}",
        "-i",
        str(audio_path),
    ]
    if end_s is not None:
        command.extend(["-t", f"{max(0.001, float(end_s) - start):.3f}"])
    command.extend(
        [
            "-ac",
            "1",
            "-ar",
            str(sample_rate),
            "-f",
            "f32le",
            "pipe:1",
        ]
    )
    result = subprocess.run(command, check=True, capture_output=True)
    return np_module.frombuffer(result.stdout, dtype=np_module.float32), sample_rate


def log_mel_summary_features_from_samples(
    samples: Any,
    sample_rate: int,
    *,
    frame_length: int = DEFAULT_FRAME_LENGTH,
    hop_length: int = DEFAULT_HOP_LENGTH,
    n_fft: int = DEFAULT_N_FFT,
    n_mels: int = DEFAULT_N_MELS,
    np: Any | None = None,
) -> Any:
    np_module = np if np is not None else _numpy()
    if sample_rate <= 0:
        raise ValueError("sample_rate must be positive")
    samples = np_module.asarray(samples, dtype=np_module.float32).reshape(-1)
    if samples.size == 0:
        raise ValueError("samples must not be empty")
    if samples.size < frame_length:
        samples = np_module.pad(samples, (0, frame_length - samples.size))
    frame_count = 1 + max(0, (samples.size - frame_length) // hop_length)
    offsets = (
        hop_length * np_module.arange(frame_count)[:, None]
        + np_module.arange(frame_length)[None, :]
    )
    frames = samples[offsets] * np_module.hanning(frame_length)
    spectrum = np_module.fft.rfft(frames, n=n_fft)
    power = (np_module.abs(spectrum) ** 2) / n_fft
    mel_filterbank = build_mel_filterbank(sample_rate, n_fft, n_mels, np=np_module)
    log_mel = np_module.log(power @ mel_filterbank.T + 1e-8)
    rms = np_module.sqrt(np_module.mean(frames**2, axis=1) + 1e-12)
    zcr = np_module.mean(
        np_module.abs(np_module.diff(np_module.signbit(frames), axis=1)),
        axis=1,
    )
    duration = samples.size / sample_rate
    return np_module.concatenate(
        [
            log_mel.mean(axis=0),
            log_mel.std(axis=0),
            np_module.percentile(log_mel, 10, axis=0),
            np_module.percentile(log_mel, 90, axis=0),
            np_module.array(
                [
                    rms.mean(),
                    rms.std(),
                    np_module.percentile(rms, 90),
                    zcr.mean(),
                    zcr.std(),
                    np_module.percentile(zcr, 90),
                    duration,
                ],
                dtype=np_module.float64,
            ),
        ]
    )


def build_mel_filterbank(
    sample_rate: int,
    n_fft: int,
    n_mels: int,
    *,
    np: Any | None = None,
) -> Any:
    np_module = np if np is not None else _numpy()

    def hz_to_mel(hz: float) -> float:
        return 2595.0 * math.log10(1.0 + hz / 700.0)

    def mel_to_hz(mel: float) -> float:
        return 700.0 * (10 ** (mel / 2595.0) - 1.0)

    mel_points = np_module.linspace(hz_to_mel(40), hz_to_mel(sample_rate / 2), n_mels + 2)
    hz_points = np_module.array([mel_to_hz(mel) for mel in mel_points])
    bins = np_module.floor((n_fft + 1) * hz_points / sample_rate).astype(int)
    filterbank = np_module.zeros((n_mels, n_fft // 2 + 1), dtype=np_module.float64)
    for mel_index in range(1, n_mels + 1):
        left, center, right = bins[mel_index - 1 : mel_index + 2]
        if center == left:
            center += 1
        if right == center:
            right += 1
        for bin_index in range(left, center):
            if 0 <= bin_index < filterbank.shape[1]:
                filterbank[mel_index - 1, bin_index] = (bin_index - left) / (
                    center - left
                )
        for bin_index in range(center, right):
            if 0 <= bin_index < filterbank.shape[1]:
                filterbank[mel_index - 1, bin_index] = (right - bin_index) / (
                    right - center
                )
    return filterbank


def _numpy() -> Any:
    try:
        import numpy as np
    except ImportError as error:
        raise ImportError(
            "Khoji audio feature extraction requires numpy. Install numpy in the "
            "caller environment before using khoji.audio_features."
        ) from error
    return np


def _cache_key_field(fields: Iterable[str]) -> str | None:
    field_set = set(fields)
    if "feature_cache_keys" in field_set:
        return "feature_cache_keys"
    if "example_ids" in field_set:
        return "example_ids"
    return None


def _span_audio_fields(
    span_or_audio_path: object,
    *,
    start_s: float | None = None,
    end_s: float | None = None,
) -> tuple[str | Path, float, float | None]:
    if isinstance(span_or_audio_path, str | Path):
        audio_path = span_or_audio_path
        default_start_s = 0.0
        default_end_s = None
    else:
        audio_path = getattr(span_or_audio_path, "audio_path")
        default_start_s = _optional_float(getattr(span_or_audio_path, "start_s", None))
        if default_start_s is None:
            default_start_s = 0.0
        default_end_s = _optional_float(getattr(span_or_audio_path, "end_s", None))
        if default_end_s is None:
            duration_s = _optional_float(getattr(span_or_audio_path, "duration_s", None))
            if duration_s is not None:
                default_end_s = default_start_s + duration_s
    return (
        audio_path,
        float(start_s) if start_s is not None else default_start_s,
        float(end_s) if end_s is not None else default_end_s,
    )


def _optional_float(value: object) -> float | None:
    try:
        if value is None or value == "":
            return None
        return float(value)
    except (TypeError, ValueError):
        return None


def _format_seconds(value: float) -> str:
    return f"{float(value):.3f}"


def _format_optional_seconds(value: float | None) -> str:
    if value is None:
        return ""
    return _format_seconds(value)


def _first_attr(obj: object, *names: str, default: str) -> str:
    for name in names:
        value = getattr(obj, name, "")
        if value:
            return str(value)
    return default
