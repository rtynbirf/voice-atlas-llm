#!/usr/bin/env python3
"""Reusable Faster-Whisper transcription contract for USE and other consumers.

The existing project-specific singing transcription remains untouched. This
entrypoint accepts any supported audio file and emits a stable JSON transcript.
For offline operation, pass a local model directory rather than a model size.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Callable


def _round_time(value):
    return round(float(value), 3) if value is not None else None


def transcribe_file(
    audio_path: str | Path,
    *,
    model_name_or_path: str = "small",
    device: str = "cpu",
    compute_type: str = "int8",
    cpu_threads: int = 2,
    language: str | None = None,
    beam_size: int = 5,
    vad_filter: bool = False,
    word_timestamps: bool = True,
    model_factory: Callable | None = None,
) -> dict:
    path = Path(audio_path)
    if not path.is_file():
        raise FileNotFoundError(f"audio file not found: {path}")
    if beam_size < 1:
        raise ValueError("beam_size must be positive")
    if cpu_threads < 1:
        raise ValueError("cpu_threads must be positive")

    if model_factory is None:
        try:
            from faster_whisper import WhisperModel
        except ImportError as exc:
            raise RuntimeError(
                "faster-whisper is not installed; install the voice-atlas-llm audio requirements"
            ) from exc
        model_factory = WhisperModel

    model = model_factory(
        model_name_or_path,
        device=device,
        compute_type=compute_type,
        cpu_threads=cpu_threads,
    )
    segments, info = model.transcribe(
        str(path),
        language=language,
        beam_size=beam_size,
        vad_filter=vad_filter,
        word_timestamps=word_timestamps,
    )

    normalized = []
    for segment in segments:
        words = []
        for word in (getattr(segment, "words", None) or []):
            words.append({
                "text": (getattr(word, "word", "") or "").strip(),
                "start": _round_time(getattr(word, "start", None)),
                "end": _round_time(getattr(word, "end", None)),
                "probability": getattr(word, "probability", None),
            })
        normalized.append({
            "start": _round_time(getattr(segment, "start", None)),
            "end": _round_time(getattr(segment, "end", None)),
            "text": (getattr(segment, "text", "") or "").strip(),
            "words": words,
        })

    return {
        "schema": "use.transcript/1",
        "language": getattr(info, "language", None),
        "language_probability": _round_time(getattr(info, "language_probability", None)),
        "segments": normalized,
        "engine": {
            "name": "faster-whisper",
            "model": model_name_or_path,
            "device": device,
            "compute_type": compute_type,
            "beam_size": beam_size,
            "vad_filter": vad_filter,
            "word_timestamps": word_timestamps,
        },
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Transcribe an audio file to USE transcript JSON")
    parser.add_argument("--audio", required=True, help="input audio file")
    parser.add_argument("--model", default="small", help="Whisper model size or local model directory")
    parser.add_argument("--device", default="cpu")
    parser.add_argument("--compute-type", default="int8")
    parser.add_argument("--cpu-threads", type=int, default=2)
    parser.add_argument("--language", default=None, help="language code; omit for auto-detection")
    parser.add_argument("--beam-size", type=int, default=5)
    parser.add_argument("--vad-filter", action="store_true")
    parser.add_argument("--no-word-timestamps", action="store_true")
    parser.add_argument("--output", default="-", help="JSON output path or - for stdout")
    args = parser.parse_args(argv)

    result = transcribe_file(
        args.audio,
        model_name_or_path=args.model,
        device=args.device,
        compute_type=args.compute_type,
        cpu_threads=args.cpu_threads,
        language=args.language,
        beam_size=args.beam_size,
        vad_filter=args.vad_filter,
        word_timestamps=not args.no_word_timestamps,
    )
    encoded = json.dumps(result, ensure_ascii=False, sort_keys=True, indent=2)
    if args.output == "-":
        print(encoded)
    else:
        Path(args.output).write_text(encoded + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
