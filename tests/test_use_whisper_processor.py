import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

from scripts.use_whisper_processor import transcribe_file


class FakeWhisperModel:
    def __init__(self, model, **kwargs):
        self.model = model
        self.kwargs = kwargs
        self.call = None

    def transcribe(self, audio_path, **kwargs):
        self.call = (audio_path, kwargs)
        words = [
            SimpleNamespace(word=" hello ", start=0.1234, end=0.4567, probability=0.98),
            SimpleNamespace(word=" world ", start=0.5, end=0.9, probability=0.97),
        ]
        segments = [
            SimpleNamespace(start=0.1, end=1.0, text=" hello world ", words=words)
        ]
        info = SimpleNamespace(language="en", language_probability=0.9942)
        return iter(segments), info


class TestUSEWhisperProcessor(unittest.TestCase):
    def test_transcript_contract_contains_language_segments_and_word_alignment(self):
        with tempfile.TemporaryDirectory() as directory:
            audio = Path(directory) / "input.wav"
            audio.write_bytes(b"fixture")
            captured = {}

            def factory(model, **kwargs):
                instance = FakeWhisperModel(model, **kwargs)
                captured["model"] = instance
                return instance

            result = transcribe_file(
                audio,
                model_name_or_path="/models/whisper-small",
                device="cpu",
                compute_type="int8",
                cpu_threads=4,
                language=None,
                beam_size=3,
                vad_filter=True,
                model_factory=factory,
            )
            self.assertEqual(result["schema"], "use.transcript/1")
            self.assertEqual(result["language"], "en")
            self.assertEqual(result["language_probability"], 0.994)
            self.assertEqual(result["segments"][0]["text"], "hello world")
            self.assertEqual(result["segments"][0]["words"][0]["text"], "hello")
            self.assertEqual(result["segments"][0]["words"][0]["start"], 0.123)
            self.assertEqual(captured["model"].model, "/models/whisper-small")
            self.assertEqual(captured["model"].kwargs["cpu_threads"], 4)
            self.assertEqual(captured["model"].call[1]["beam_size"], 3)
            self.assertTrue(captured["model"].call[1]["vad_filter"])

    def test_missing_audio_is_rejected_before_model_load(self):
        with tempfile.TemporaryDirectory() as directory:
            with self.assertRaises(FileNotFoundError):
                transcribe_file(Path(directory) / "missing.wav", model_factory=FakeWhisperModel)

    def test_invalid_beam_size_is_rejected(self):
        with tempfile.TemporaryDirectory() as directory:
            audio = Path(directory) / "input.wav"
            audio.write_bytes(b"fixture")
            with self.assertRaises(ValueError):
                transcribe_file(audio, beam_size=0, model_factory=FakeWhisperModel)


if __name__ == "__main__":
    unittest.main()
