"""Stage 6: render per-segment MP4 clips.

Each clip = [ visual backdrop (image/video) with camera motion + overlays ]
muxed with that segment's voice track.

Uses moviepy. The visual backdrop comes from segment._visual_path (populated
by the artifacts stage). The voice track comes from segment._voice_path.

Final clip duration = max(authored duration_sec, voice_duration + 0.5s tail).
"""

from __future__ import annotations

from pathlib import Path

from videogen.pipeline import PipelineContext
from videogen.schema import (
    ContentScreenRecording,
    SegmentSpec,
)


def render_clips(ctx: PipelineContext) -> None:
    # Late import — moviepy is heavy
    from moviepy import (
        AudioFileClip,
        ColorClip,
        CompositeVideoClip,
        ImageClip,
        TextClip,
        VideoFileClip,
    )

    W, H = 1920, 1080
    fps = 30

    for seg in ctx.spec.segments:
        out = ctx.clips_dir / f"{seg.id}.mp4"
        if out.exists() and not ctx.force:
            setattr(seg, "_clip_path", out)
            continue

        visual_path = Path(getattr(seg, "_visual_path"))
        voice_path = Path(getattr(seg, "_voice_path"))
        voice_dur = float(getattr(seg, "_voice_duration_sec") or seg.duration_sec)
        target_dur = max(seg.duration_sec, voice_dur + 0.4)

        # ── base visual clip ─────────────────────────────────────────────
        if isinstance(seg.content, ContentScreenRecording):
            base = VideoFileClip(str(visual_path))
            clip = seg.content.clip or {}
            if clip:
                base = base.subclipped(clip.get("start_ms", 0) / 1000,
                                       (clip.get("end_ms", base.duration * 1000)) / 1000)
            base = _fit(base, W, H)
            if base.duration < target_dur:
                base = base.with_duration(target_dur)
        else:
            img = ImageClip(str(visual_path)).with_duration(target_dur)
            img = _fit(img, W, H)
            base = _apply_camera(img, seg, target_dur, W, H)

        layers = [ColorClip(size=(W, H), color=(11, 18, 32)).with_duration(target_dur), base]

        # ── overlays (lower-thirds, badges, highlight boxes) ─────────────
        for ov in (seg.overlays or []):
            at = ov.at_sec or 0.0
            dur = ov.duration_sec or (target_dur - at)
            if ov.type == "lower_third":
                layers.extend(_lower_third(ov.payload, at, dur, W, H, ctx))
            elif ov.type == "badge":
                layers.append(_badge(ov.payload, at, dur, W, H, ctx))
            elif ov.type == "highlight_box":
                layers.append(_highlight_box(ov.payload, at, dur, W, H))

        # ── burned captions: disabled (SRT sidecar is still generated) ───
        # Previously added bottom-pill captions per phrase. Turned off —
        # narration is delivered via the audio track + the .srt file.

        composite = CompositeVideoClip(layers, size=(W, H)).with_duration(target_dur)

        # ── audio ────────────────────────────────────────────────────────
        audio = AudioFileClip(str(voice_path))
        composite = composite.with_audio(audio)

        composite.write_videofile(
            str(out),
            fps=fps,
            codec="libx264",
            audio_codec="aac",
            preset="medium",
            threads=4,
            logger=None,
        )
        # cleanup
        composite.close()
        audio.close()

        setattr(seg, "_clip_path", out)
        ctx.log.append(f"render[{seg.id}]: {out.name} ({target_dur:.1f}s)")


# ── Camera motion ───────────────────────────────────────────────────────────


def _apply_camera(img_clip, seg: SegmentSpec, dur: float, W: int, H: int):
    cam = seg.camera
    if cam is None or cam.motion == "static":
        return img_clip

    intensity = {"subtle": 0.06, "medium": 0.12, "strong": 0.20}.get(cam.intensity or "subtle", 0.06)

    if cam.motion == "push_in":
        return img_clip.resized(lambda t: 1.0 + intensity * (t / dur))
    if cam.motion == "pull_out":
        return img_clip.resized(lambda t: 1.0 + intensity * (1 - t / dur))
    if cam.motion == "ken_burns":
        # gentle diagonal drift
        return (img_clip
                .resized(lambda t: 1.0 + intensity * (t / dur))
                .with_position(lambda t: (-30 * (t / dur), -20 * (t / dur))))
    if cam.motion == "pan_right":
        return img_clip.with_position(lambda t: (-intensity * W * (t / dur), 0))
    if cam.motion == "pan_left":
        return img_clip.with_position(lambda t: (-intensity * W * (1 - t / dur), 0))
    return img_clip


def _fit(clip, W, H):
    cw, ch = clip.size
    scale = min(W / cw, H / ch)
    return clip.resized(scale).with_position("center")


# ── Overlays ────────────────────────────────────────────────────────────────


def _lower_third(payload: dict, at: float, dur: float, W: int, H: int, ctx):
    """Top-left chyron — rendered as a PIL image for pixel-perfect control.

    Returns a single ImageClip layer, wrapped in a list for caller compatibility.
    """
    import tempfile
    from moviepy import ImageClip
    from PIL import Image, ImageDraw, ImageFont

    title = payload.get("title", "") or ""
    subtitle = payload.get("subtitle", "") or ""

    title_font = _pil_font(44)
    sub_font = _pil_font(24) if subtitle else None

    pad_x, pad_y = 32, 26
    gap = 14
    accent_w = 6

    # Measure with PIL's textbbox — includes ascenders/descenders accurately
    dummy = Image.new("RGBA", (1, 1))
    d = ImageDraw.Draw(dummy)
    tbox = d.textbbox((0, 0), title, font=title_font)
    tw = tbox[2] - tbox[0]
    th = tbox[3] - tbox[1]
    t_offset_y = -tbox[1]                           # PIL baseline offset

    if sub_font:
        sbox = d.textbbox((0, 0), subtitle, font=sub_font)
        sw = sbox[2] - sbox[0]
        sh = sbox[3] - sbox[1]
        s_offset_y = -sbox[1]
    else:
        sw = sh = s_offset_y = 0

    box_w = accent_w + pad_x + max(tw, sw) + pad_x
    box_h = pad_y + th + (gap + sh if subtitle else 0) + pad_y

    # Compose the pill
    img = Image.new("RGBA", (box_w, box_h), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)
    # bg (92% opacity of surface color #111827)
    draw.rectangle([0, 0, box_w, box_h], fill=(17, 24, 39, 235))
    # accent bar (opaque)
    ar, ag, ab = _hex(ctx.spec.brand.accent_color)
    draw.rectangle([0, 0, accent_w, box_h], fill=(ar, ag, ab, 255))
    # title
    text_x = accent_w + pad_x
    title_y_in_box = pad_y + t_offset_y
    draw.text((text_x, title_y_in_box), title, font=title_font, fill=(255, 255, 255, 255))
    if subtitle:
        sub_y_in_box = pad_y + th + gap + s_offset_y
        draw.text((text_x, sub_y_in_box), subtitle, font=sub_font, fill=(203, 213, 225, 255))

    # Write to a temp PNG + create an ImageClip
    tmp = tempfile.NamedTemporaryFile(suffix=".png", delete=False)
    img.save(tmp.name)

    # Resolve position — default top_left. Keeps existing specs unchanged,
    # lets diagram/screenshot segments push the pill out of the content area.
    pos = (payload.get("position") or "top_left").lower()
    margin = 60
    if pos == "top_right":
        xy = (W - box_w - margin, margin)
    elif pos == "bottom_left":
        xy = (margin, H - box_h - margin)
    elif pos == "bottom_right":
        xy = (W - box_w - margin, H - box_h - margin)
    else:  # top_left
        xy = (margin, margin)

    clip = (ImageClip(tmp.name, transparent=True)
            .with_duration(dur).with_start(at)
            .with_position(xy))
    return [clip]


def _pil_font(size: int):
    """Resolve a PIL font. Prefer Inter/Helvetica Bold; fall back gracefully."""
    from PIL import ImageFont
    for p in [
        "/System/Library/Fonts/Supplemental/Arial Bold.ttf",
        "/System/Library/Fonts/HelveticaNeue.ttc",
        "/System/Library/Fonts/Helvetica.ttc",
    ]:
        if Path(p).exists():
            try:
                return ImageFont.truetype(p, size)
            except Exception:
                pass
    return ImageFont.load_default()


def _badge(payload: dict, at: float, dur: float, W: int, H: int, ctx):
    from moviepy import TextClip
    text = payload.get("text", "")
    color = payload.get("color", ctx.spec.brand.accent_color)
    return (TextClip(text=f"  {text}  ", font=_fontpath(), font_size=42,
                     color="black", bg_color=color, method="label")
            .with_duration(dur).with_start(at)
            .with_position(("right", 80)))


def _highlight_box(payload: dict, at: float, dur: float, W: int, H: int):
    from moviepy import ColorClip, CompositeVideoClip, TextClip
    box = payload.get("box", {})
    label = payload.get("label", "")
    x = int(box.get("x", 0.1) * W)
    y = int(box.get("y", 0.1) * H)
    w = int(box.get("w", 0.3) * W)
    h = int(box.get("h", 0.3) * H)
    stroke = ColorClip(size=(w, h), color=(245, 158, 11)).with_opacity(0.25).with_duration(dur)
    layers = [stroke.with_position((x, y))]
    if label:
        txt = (TextClip(text=label, font=_fontpath(), font_size=32, color="white",
                        bg_color="#F59E0B", method="label")
               .with_duration(dur).with_position((x, y + h + 12)))
        layers.append(txt)
    return CompositeVideoClip(layers, size=(W, H)).with_start(at).with_duration(dur)


# ── Captions ────────────────────────────────────────────────────────────────


def _caption_clips(script: str, voice_dur: float, W: int, H: int, ctx):
    """Bottom-anchored captions with a semi-transparent pill background.

    - Phrases are 5–6 words, so they fit on 1–2 lines.
    - The pill is measured to the text (no fixed size), anchored by bottom edge.
    - Caption bottom sits at H - 100, so the text can never leave the frame.
    """
    from moviepy import ColorClip, TextClip
    words = script.split()
    if not words or voice_dur <= 0:
        return []

    phrases: list[list[str]] = []
    cur: list[str] = []
    for w in words:
        cur.append(w)
        if len(cur) >= 6 or w.endswith((".", "!", "?", ":", ";")):
            phrases.append(cur)
            cur = []
    if cur:
        phrases.append(cur)
    per = voice_dur / max(len(phrases), 1)

    font = _fontpath()
    font_size = 38
    max_text_w = int(W * 0.70)
    pad_x, pad_y = 26, 14
    bottom_margin = 100

    clips: list = []
    for i, phrase in enumerate(phrases):
        text = " ".join(phrase)
        start = i * per
        t = TextClip(
            text=text, font=font, font_size=font_size, color="white",
            method="caption", size=(max_text_w, None), text_align="center",
        )
        tw, th = t.size
        box_w = tw + pad_x * 2
        box_h = th + pad_y * 2
        y_top = H - bottom_margin - box_h
        x_left = (W - box_w) // 2

        bg = (ColorClip(size=(box_w, box_h), color=(0, 0, 0))
              .with_opacity(0.72).with_duration(per).with_start(start)
              .with_position((x_left, y_top)))
        t = (t.with_duration(per).with_start(start)
             .with_position((x_left + pad_x, y_top + pad_y)))
        clips.append(bg)
        clips.append(t)
    return clips


# ── Helpers ──────────────────────────────────────────────────────────────────


def _fontpath() -> str:
    # Prefer Inter if installed, else fall back to system
    candidates = [
        "/System/Library/Fonts/Supplemental/Arial Bold.ttf",
        "/System/Library/Fonts/Helvetica.ttc",
        "/System/Library/Fonts/SFNS.ttf",
    ]
    for p in candidates:
        if Path(p).exists():
            return p
    return "Arial"


def _hex(s: str) -> tuple[int, int, int]:
    s = s.lstrip("#")
    return (int(s[0:2], 16), int(s[2:4], 16), int(s[4:6], 16))
