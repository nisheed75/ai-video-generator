"""Stage 4: AI director.

Fills in visual cadence decisions the author didn't specify:
 - camera motion (default Ken Burns for static visuals, static for terminal/code)
 - overlay timing (if not pre-authored)
 - transition_out fallback
 - music density (intro/outro peaks, demo dips)

The heuristics below are rule-based and deterministic. A future upgrade can
hand this off to Claude for taste decisions — interface is stable.

Director output is stashed on `segment.direction` as a dict.
"""

from __future__ import annotations

from videogen.pipeline import PipelineContext
from videogen.schema import (
    CameraHint,
    SegmentSpec,
)


# Default camera motions per kind
KIND_CAMERA: dict[str, tuple[str, str]] = {
    "title_card":        ("push_in", "subtle"),
    "screenshot":        ("ken_burns", "subtle"),
    "screen_recording":  ("static", "subtle"),
    "artifact_showcase": ("push_in", "subtle"),
    "terminal":          ("static", "subtle"),
    "code_walkthrough":  ("static", "subtle"),
    "diagram":           ("pull_out", "subtle"),
    "chart":             ("push_in", "subtle"),
    "split_view":        ("static", "subtle"),
    "cta":               ("push_in", "medium"),
    "custom":            ("static", "subtle"),
}


def direct(ctx: PipelineContext) -> None:
    segs = ctx.spec.segments
    for i, seg in enumerate(segs):
        d: dict = {}

        # ── Camera ────────────────────────────────────────────────────────
        if seg.camera is None:
            motion, intensity = KIND_CAMERA.get(seg.kind, ("static", "subtle"))
            seg.camera = CameraHint(motion=motion, intensity=intensity)  # type: ignore[arg-type]
        d["camera"] = {"motion": seg.camera.motion, "intensity": seg.camera.intensity}

        # ── Transition ────────────────────────────────────────────────────
        if seg.transition_out == "cut":
            # HOOK → CONTEXT benefits from fade; within-demo benefits from cut
            next_tag = segs[i + 1].tag if i + 1 < len(segs) else None
            if seg.tag in ("HOOK", "BENEFIT") or next_tag in ("CTA", "OUTRO", "BENEFIT"):
                seg.transition_out = "fade"
        d["transition_out"] = seg.transition_out

        # ── Music density ────────────────────────────────────────────────
        # HOOK + CTA: louder; DEMO: ducked further to keep voice clean
        if seg.tag in ("HOOK", "CTA", "OUTRO", "BENEFIT"):
            d["music_density"] = "peak"
        elif seg.tag == "DEMO":
            d["music_density"] = "dip"
        else:
            d["music_density"] = "normal"

        # ── Auto-captions ────────────────────────────────────────────────
        # Every segment gets burned captions by default (accessibility + muted viewing).
        d["captions"] = "burn_in"

        # ── Per-kind fine-tuning ─────────────────────────────────────────
        if seg.kind == "terminal":
            d["typing_animation"] = True
            d["typing_cps"] = 40
        if seg.kind == "code_walkthrough" and seg.content.__dict__.get("focus_lines"):
            d["line_focus_animation"] = True
            d["focus_fade_ms"] = 300

        seg.direction = d
        ctx.log.append(f"director[{seg.id}]: camera={seg.camera.motion}/{seg.camera.intensity}, "
                       f"trans={seg.transition_out}, music={d['music_density']}")
