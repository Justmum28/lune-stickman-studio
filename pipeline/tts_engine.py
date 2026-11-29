"""Text-to-speech for the voiceover.

Main choice (from the class): F5-TTS. When the user has uploaded a voice
sample it is used as the F5-TTS reference audio, which clones the voice.
Fallback: Kokoro, used when F5-TTS is unavailable or fails.

Both engines write a WAV file of the full narration.
"""

import os
import subprocess


def synthesize(text, out_wav, voice_sample=None, log=print):
    """Generate narration audio. Returns out_wav."""
    # F5-TTS is the cloning engine: its infer() requires a reference
    # file and reference text, so without an uploaded voice sample it
    # can only fail (seen in both test runs on 29 Nov 2026:
    # "F5TTS.infer() missing 2 required positional arguments"). When
    # there is no sample, go straight to Kokoro instead of paying the
    # model-load time for a guaranteed failure.
    if voice_sample and os.path.exists(voice_sample):
        try:
            _f5_tts(text, out_wav, voice_sample, log)
            return out_wav
        except Exception as exc:  # fall back to Kokoro, as taught in class
            log(f"F5-TTS failed ({exc}); falling back to Kokoro.")
    else:
        log("No voice sample set; using Kokoro for the voiceover.")
    _kokoro(text, out_wav, log)
    return out_wav


def _ref_text(sample_path, log):
    """Transcribe the reference sample so F5-TTS can clone from it."""
    try:
        from faster_whisper import WhisperModel
        model = WhisperModel("base", device="cpu", compute_type="int8")
        segments, _ = model.transcribe(sample_path)
        return " ".join(s.text for s in segments).strip()
    except Exception as exc:
        log(f"Could not transcribe voice sample ({exc}); "
            "cloning will use the sample without a reference text.")
        return ""


def _f5_tts(text, out_wav, voice_sample, log):
    from f5_tts.api import F5TTS

    tts = F5TTS()
    if voice_sample and os.path.exists(voice_sample):
        ref_text = _ref_text(voice_sample, log)
        log("Generating voiceover with F5-TTS using your cloned voice.")
        wav, sr, _ = tts.infer(
            ref_file=voice_sample, ref_text=ref_text, gen_text=text)
    else:
        log("Generating voiceover with F5-TTS (default voice).")
        wav, sr, _ = tts.infer(gen_text=text)
    import soundfile as sf
    sf.write(out_wav, wav, sr)


def _kokoro(text, out_wav, log):
    from kokoro import KPipeline
    import soundfile as sf

    log("Generating voiceover with Kokoro.")
    pipeline = KPipeline(lang_code="a")  # American English voice set
    chunks = []
    sr = 24000
    for _, _, audio in pipeline(text, voice="af_heart"):
        chunks.append(audio)
    if not chunks:
        raise RuntimeError("Kokoro produced no audio.")
    import numpy as np
    sf.write(out_wav, np.concatenate(chunks), sr)


def audio_seconds(path):
    """Duration of an audio file in seconds, via ffprobe."""
    out = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration",
         "-of", "default=noprint_wrappers=1:nokey=1", path],
        capture_output=True, text=True, check=True)
    return float(out.stdout.strip())
