"""Stage 1: load + validate the VideoSpec YAML."""

from __future__ import annotations

from pathlib import Path

import yaml

from videogen.schema import VideoSpec


def load(path: Path) -> tuple[VideoSpec, list[str]]:
    """Parse YAML, validate into VideoSpec, return (spec, warnings)."""
    with open(path) as f:
        data = yaml.safe_load(f)

    spec = VideoSpec.model_validate(data)
    warnings: list[str] = []

    # Asset path check (soft — we warn, runtime resolves at use time)
    base = path.parent
    missing = spec.validate_asset_paths(base)
    for m in missing:
        warnings.append(f"asset not found at load time: {m}")

    # Soft validation rules from the spec doc
    total = sum(s.duration_sec for s in spec.segments)
    target = spec.duration_target_sec
    if abs(total - target) / target > 0.2:
        warnings.append(
            f"sum of segment durations ({total:.1f}s) is more than 20% off target "
            f"({target:.1f}s) — renderer will fit, but consider re-pacing"
        )

    hooks = [s for s in spec.segments if s.tag == "HOOK"]
    if len(hooks) != 1 or spec.segments[0].tag != "HOOK":
        warnings.append("recommend exactly one HOOK segment, as segment 0")

    closers = [s for s in spec.segments if s.tag in ("CTA", "OUTRO")]
    if not closers or spec.segments[-1].tag not in ("CTA", "OUTRO"):
        warnings.append("recommend a CTA or OUTRO as the last segment")

    # Word-count sanity
    for seg in spec.segments:
        words = len(seg.script.split())
        expected = spec.narrator.wpm / 60 * seg.duration_sec
        if words > expected * 1.25:
            warnings.append(
                f"segment '{seg.id}': script ~{words} words, duration fits "
                f"~{expected:.0f} words at {spec.narrator.wpm} wpm — TTS will race"
            )
        elif words < expected * 0.5:
            warnings.append(
                f"segment '{seg.id}': script ~{words} words, duration fits "
                f"~{expected:.0f} words — consider shortening duration"
            )

    return spec, warnings
