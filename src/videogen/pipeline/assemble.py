"""Stage 7: assemble per-segment clips into the final video.

 - Applies transitions (cut / fade / wipe / zoom).
 - Overlays a single music bed across the full video, with per-segment ducking
   based on direction.music_density ("peak" / "normal" / "dip").
 - Writes an SRT sidecar from segment scripts.
"""

from __future__ import annotations

from pathlib import Path

from videogen.pipeline import PipelineContext


def assemble(ctx: PipelineContext) -> None:
    from moviepy import (
        AudioFileClip,
        CompositeAudioClip,
        VideoFileClip,
        concatenate_videoclips,
    )
    try:
        from moviepy.audio.fx import AudioFadeIn, AudioFadeOut, MultiplyVolume
    except ImportError:
        AudioFadeIn = AudioFadeOut = MultiplyVolume = None  # type: ignore

    try:
        from moviepy.video.fx import CrossFadeIn, FadeIn, FadeOut
    except ImportError:
        CrossFadeIn = FadeIn = FadeOut = None  # type: ignore

    # ── Load per-segment clips ───────────────────────────────────────────
    clips = []
    for seg in ctx.spec.segments:
        c = VideoFileClip(str(getattr(seg, "_clip_path")))
        # Apply transition-in where appropriate (fade into HOOK + after-fade)
        if seg.transition_out == "fade" and FadeOut is not None:
            c = c.with_effects([FadeOut(0.4)])
        clips.append(c)

    # Chain with crossfades where the previous segment asked for fade
    chained = _chain(clips, ctx)

    # ── Music bed ────────────────────────────────────────────────────────
    music = _music_bed(ctx, chained.duration)
    if music is not None:
        final_audio = CompositeAudioClip([chained.audio, music])
        chained = chained.with_audio(final_audio)

    # ── Write final MP4 ──────────────────────────────────────────────────
    chained.write_videofile(
        str(ctx.final_path),
        fps=30,
        codec="libx264",
        audio_codec="aac",
        preset="medium",
        threads=4,
        logger="bar",
    )
    chained.close()
    ctx.log.append(f"assemble: wrote {ctx.final_path}")

    # ── SRT sidecar ──────────────────────────────────────────────────────
    _write_srt(ctx)


def _chain(clips, ctx):
    """Concatenate clips, using 'compose' method if any fade transitions present."""
    from moviepy import concatenate_videoclips
    has_fade = any(seg.transition_out != "cut" for seg in ctx.spec.segments)
    method = "compose" if has_fade else "chain"
    return concatenate_videoclips(clips, method=method)


def _music_bed(ctx: PipelineContext, total_dur: float):
    """Look up a music file under assets/music/<track>.{mp3,wav,m4a}."""
    from moviepy import AudioFileClip
    try:
        from moviepy.audio.fx import MultiplyVolume
    except ImportError:
        MultiplyVolume = None

    mc = ctx.spec.default_music
    if mc is None:
        return None

    # Resolve track path: absolute, repo-relative, then assets/music/
    repo_root = Path(__file__).parent.parent.parent.parent
    candidates = [
        Path(mc.track),
        ctx.spec_path.parent / mc.track,
        repo_root / "assets" / "music" / f"{mc.track}.mp3",
        repo_root / "assets" / "music" / f"{mc.track}.wav",
        repo_root / "assets" / "music" / f"{mc.track}.m4a",
    ]
    for p in candidates:
        if p.exists():
            a = AudioFileClip(str(p))
            # Loop to cover total duration
            from moviepy.audio.AudioClip import concatenate_audioclips
            loops = []
            t = 0.0
            while t < total_dur:
                loops.append(a)
                t += a.duration
            looped = concatenate_audioclips(loops).subclipped(0, total_dur)
            # Ducking: target volume_db → linear gain
            import math
            gain = 10 ** (mc.volume_db / 20.0)
            if MultiplyVolume is not None:
                looped = looped.with_effects([MultiplyVolume(gain)])
            else:
                looped = looped.with_volume_scaled(gain)  # older moviepy
            return looped
    ctx.log.append(f"assemble: music track not found ({mc.track}) — skipping music bed")
    return None


def _write_srt(ctx: PipelineContext) -> None:
    lines = []
    t = 0.0
    idx = 1
    for seg in ctx.spec.segments:
        dur = float(getattr(seg, "_voice_duration_sec") or seg.duration_sec)
        # Split script into ~8-word phrases
        words = seg.script.split()
        phrases = []
        cur = []
        for w in words:
            cur.append(w)
            if len(cur) >= 8 or w.endswith((".", "!", "?")):
                phrases.append(cur)
                cur = []
        if cur:
            phrases.append(cur)
        per = dur / max(len(phrases), 1)
        for phrase in phrases:
            start = t
            end = t + per
            lines.append(f"{idx}")
            lines.append(f"{_srt_ts(start)} --> {_srt_ts(end)}")
            lines.append(" ".join(phrase))
            lines.append("")
            idx += 1
            t = end
        # Segment gap (not real — t already at seg end)
    ctx.srt_path.write_text("\n".join(lines))
    ctx.log.append(f"assemble: wrote {ctx.srt_path}")


def _srt_ts(sec: float) -> str:
    ms = int(round(sec * 1000))
    h = ms // 3_600_000
    m = (ms % 3_600_000) // 60_000
    s = (ms % 60_000) // 1000
    mmm = ms % 1000
    return f"{h:02d}:{m:02d}:{s:02d},{mmm:03d}"
