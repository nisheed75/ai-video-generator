"""Stage 2: refine each segment's script via Claude.

The refiner is a light touch:
 - tightens language to target word count (derived from duration × wpm)
 - applies the video's `tone` + narrator `style`
 - preserves proper nouns, numbers, and intent

In --dry-run mode, scripts pass through unchanged.
"""

from __future__ import annotations

import os

from videogen.pipeline import PipelineContext
from videogen.schema import SegmentSpec, VideoSpec

SYSTEM_PROMPT = """\
You polish narration scripts for async product launch videos.

Rules:
1. Return ONLY the revised script text. No preamble, no quotes, no explanation.
2. Preserve proper nouns, commands, numbers, and technical terms verbatim.
3. Target word count: {target_words} words (soft ±10%).
4. Match tone: {tone}.
5. Match narrator style: {style}.
6. Keep sentences short enough to breathe through. No run-ons.
7. Do not add marketing fluff. Do not add words the author didn't imply.
8. Contractions are fine; they sound natural in narration.
"""


def refine(ctx: PipelineContext) -> None:
    spec = ctx.spec

    if ctx.dry_run:
        ctx.log.append("refine: dry-run — scripts unchanged")
        return

    if not os.environ.get("ANTHROPIC_API_KEY"):
        ctx.log.append("refine: ANTHROPIC_API_KEY not set — scripts unchanged")
        return

    try:
        from anthropic import Anthropic
    except ImportError:
        ctx.log.append("refine: anthropic SDK not installed — scripts unchanged")
        return

    client = Anthropic()
    for seg in spec.segments:
        target = int(spec.narrator.wpm / 60 * seg.duration_sec)
        system = SYSTEM_PROMPT.format(
            target_words=target,
            tone=spec.tone,
            style=spec.narrator.style or "neutral",
        )
        user = f"<original_script>\n{seg.script}\n</original_script>\n\nRevise."

        msg = client.messages.create(
            model="claude-sonnet-4-6",
            max_tokens=600,
            system=[{"type": "text", "text": system, "cache_control": {"type": "ephemeral"}}],
            messages=[{"role": "user", "content": user}],
        )
        new_script = _text(msg).strip()
        if new_script and len(new_script) > 10:
            seg.script = new_script
            ctx.log.append(f"refine[{seg.id}]: {target} target words, got {len(new_script.split())}")


def _text(msg) -> str:
    for block in msg.content:
        if getattr(block, "type", None) == "text":
            return block.text
    return ""
