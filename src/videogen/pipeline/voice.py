"""Stage 5: TTS narration.

Provider priority (first available wins):
  1. Edge TTS — FREE, no key needed, high quality Microsoft neural voices
  2. OpenAI (if OPENAI_API_KEY and openai SDK installed)
  3. ElevenLabs (if ELEVEN_API_KEY and elevenlabs SDK installed)
  4. `say` on macOS (local fallback; still produces valid audio)
  5. Dry-run: synthesize silent WAV of expected duration (based on wpm)

Override with `narrator.provider` in the spec ("edge" | "openai" | "elevenlabs").

Each segment's audio lands at ctx.voice_dir/<segment_id>.mp3 or .wav and the
actual duration is stashed as segment._voice_duration_sec.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import wave
from pathlib import Path

from videogen.pipeline import PipelineContext
from videogen.schema import SegmentSpec, VideoSpec


def synthesize(ctx: PipelineContext) -> None:
    provider = _pick_provider(ctx)
    ctx.log.append(f"voice: provider={provider}")

    for seg in ctx.spec.segments:
        out = ctx.voice_dir / f"{seg.id}.mp3"
        if out.exists() and not ctx.force:
            setattr(seg, "_voice_path", out)
            setattr(seg, "_voice_duration_sec", _duration_sec(out))
            continue

        if provider == "dry":
            out = ctx.voice_dir / f"{seg.id}.wav"
            _silent_wav(out, _estimate_sec(seg, ctx.spec))
        elif provider == "edge":
            _edge_tts(seg, ctx.spec, out)
        elif provider == "openai":
            _openai_tts(seg, ctx.spec, out)
        elif provider == "elevenlabs":
            _eleven_tts(seg, ctx.spec, out)
        elif provider == "say":
            out = out.with_suffix(".aiff")
            _macos_say(seg, ctx.spec, out)
        else:
            out = ctx.voice_dir / f"{seg.id}.wav"
            _silent_wav(out, _estimate_sec(seg, ctx.spec))

        setattr(seg, "_voice_path", out)
        setattr(seg, "_voice_duration_sec", _duration_sec(out))
        ctx.log.append(f"voice[{seg.id}]: {out.name} ({getattr(seg, '_voice_duration_sec'):.1f}s)")


def _pick_provider(ctx: PipelineContext) -> str:
    if ctx.dry_run:
        return "dry"

    # Spec override wins
    requested = ctx.spec.narrator.provider
    if requested == "edge":
        if _has("edge_tts"):
            return "edge"
    elif requested == "openai":
        if os.environ.get("OPENAI_API_KEY") and _has("openai"):
            return "openai"
    elif requested == "elevenlabs":
        if (os.environ.get("ELEVEN_API_KEY") or os.environ.get("ELEVENLABS_API_KEY")) and _has("elevenlabs"):
            return "elevenlabs"

    # Auto — free first
    if _has("edge_tts"):
        return "edge"
    if os.environ.get("OPENAI_API_KEY") and _has("openai"):
        return "openai"
    if (os.environ.get("ELEVEN_API_KEY") or os.environ.get("ELEVENLABS_API_KEY")) and _has("elevenlabs"):
        return "elevenlabs"
    if shutil.which("say"):
        return "say"
    return "dry"


def _has(mod: str) -> bool:
    try:
        __import__(mod)
        return True
    except ImportError:
        return False


# ── Edge TTS (free) ─────────────────────────────────────────────────────────


# Map short-name voices (OpenAI-style) to Microsoft neural voices, and accept
# full neural voice IDs directly (e.g. "en-US-AvaNeural").
EDGE_VOICE_MAP = {
    "nova":    "en-US-AvaNeural",        # warm, polished, conversational
    "alloy":   "en-US-AndrewNeural",     # smooth male
    "echo":    "en-US-GuyNeural",        # confident male
    "fable":   "en-GB-RyanNeural",       # British male
    "onyx":    "en-US-BrianNeural",      # deep male
    "shimmer": "en-US-JennyNeural",      # enthusiastic female
    "aria":    "en-US-AriaNeural",
    "ava":     "en-US-AvaNeural",
    "jenny":   "en-US-JennyNeural",
    "guy":     "en-US-GuyNeural",
}


def _edge_voice(requested: str) -> str:
    if requested in EDGE_VOICE_MAP:
        return EDGE_VOICE_MAP[requested]
    # Already a full neural voice id like "en-US-AvaNeural"
    if "-" in requested and requested.endswith("Neural"):
        return requested
    return EDGE_VOICE_MAP["nova"]


def _edge_tts(seg: SegmentSpec, spec: VideoSpec, out: Path) -> None:
    """Synthesize via Microsoft Edge TTS. Free, high-quality neural voices."""
    import asyncio
    import edge_tts

    voice = _edge_voice(spec.narrator.voice)
    # Rate adjustment: narrator.wpm vs edge default ~170wpm
    default_wpm = 170
    rate_pct = int(round((spec.narrator.wpm - default_wpm) / default_wpm * 100))
    rate_str = f"{rate_pct:+d}%" if rate_pct != 0 else "+0%"

    async def _run():
        communicate = edge_tts.Communicate(seg.script, voice, rate=rate_str)
        await communicate.save(str(out))

    asyncio.run(_run())


# ── OpenAI TTS ──────────────────────────────────────────────────────────────


def _openai_tts(seg: SegmentSpec, spec: VideoSpec, out: Path) -> None:
    from openai import OpenAI
    client = OpenAI()
    # tts-1-hd voices: alloy, echo, fable, onyx, nova, shimmer
    voice = spec.narrator.voice or "nova"
    resp = client.audio.speech.create(
        model="tts-1-hd",
        voice=voice,
        input=seg.script,
        response_format="mp3",
    )
    resp.stream_to_file(str(out))


# ── ElevenLabs ──────────────────────────────────────────────────────────────


def _eleven_tts(seg: SegmentSpec, spec: VideoSpec, out: Path) -> None:
    from elevenlabs import save
    from elevenlabs.client import ElevenLabs
    client = ElevenLabs(api_key=os.environ.get("ELEVEN_API_KEY") or os.environ.get("ELEVENLABS_API_KEY"))
    audio = client.generate(text=seg.script, voice=spec.narrator.voice, model="eleven_turbo_v2_5")
    save(audio, str(out))


# ── macOS `say` ─────────────────────────────────────────────────────────────


def _macos_say(seg: SegmentSpec, spec: VideoSpec, out: Path) -> None:
    # OpenAI voice → mac voice rough mapping
    voice_map = {
        "nova": "Samantha", "alloy": "Alex", "echo": "Fred",
        "fable": "Daniel", "onyx": "Ryan", "shimmer": "Victoria",
    }
    mac_voice = voice_map.get(spec.narrator.voice, "Samantha")
    subprocess.run(
        ["say", "-v", mac_voice, "-r", str(spec.narrator.wpm), "-o", str(out), seg.script],
        check=True,
    )


# ── Silent fallback ─────────────────────────────────────────────────────────


def _silent_wav(out: Path, duration_sec: float) -> None:
    sr = 24000
    frames = int(duration_sec * sr)
    with wave.open(str(out), "w") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(sr)
        w.writeframes(b"\x00\x00" * frames)


# ── Duration probing ────────────────────────────────────────────────────────


def _duration_sec(path: Path) -> float:
    """Probe audio duration. Tries ffprobe, falls back to wave module for WAV."""
    if path.suffix.lower() == ".wav":
        try:
            with wave.open(str(path)) as w:
                return w.getnframes() / w.getframerate()
        except Exception:
            pass
    # ffprobe
    try:
        out = subprocess.check_output(
            ["ffprobe", "-v", "error", "-show_entries", "format=duration",
             "-of", "default=noprint_wrappers=1:nokey=1", str(path)],
            stderr=subprocess.DEVNULL,
        )
        return float(out.strip())
    except Exception:
        return 0.0


def _estimate_sec(seg: SegmentSpec, spec: VideoSpec) -> float:
    words = max(1, len(seg.script.split()))
    return max(seg.duration_sec, words / spec.narrator.wpm * 60.0)
