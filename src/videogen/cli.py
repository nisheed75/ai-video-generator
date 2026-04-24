"""CLI: `videogen <spec.yaml> [--dry-run] [--force] [--output DIR] [--stage STAGE]`.

Stages can be run individually for iteration:
  --stage load|refine|artifacts|director|voice|render|assemble|publish|all  (default: all)

--dry-run skips paid API calls (TTS, Claude refinement) and produces a silent,
narrated-caption-only video. Useful for iterating on timing/visuals.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from videogen.pipeline import PipelineContext, load as load_mod
from videogen.pipeline import (
    artifacts,
    assemble,
    director,
    publish,
    refine,
    render,
    voice,
)


STAGES = ["load", "refine", "artifacts", "director", "voice", "render", "assemble", "publish"]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="videogen", description="Render a VideoSpec into an MP4.")
    parser.add_argument("spec", type=Path, help="Path to the VideoSpec YAML")
    parser.add_argument("--output", type=Path, default=Path("output"), help="Output root (default: output/)")
    parser.add_argument("--dry-run", action="store_true", help="Skip TTS + Claude — silent render")
    parser.add_argument("--force", action="store_true", help="Re-run stages even if outputs exist")
    parser.add_argument("--stage", choices=STAGES + ["all"], default="all")
    parser.add_argument("--from-stage", choices=STAGES, help="Start from this stage (run this and all after)")
    parser.add_argument("--validate-only", action="store_true", help="Just parse + validate, no render")
    args = parser.parse_args(argv)

    if not args.spec.exists():
        print(f"error: spec not found: {args.spec}", file=sys.stderr)
        return 2

    # Stage 1 always runs
    print(f"→ load {args.spec}")
    spec, warnings = load_mod.load(args.spec)
    for w in warnings:
        print(f"  ⚠ {w}")
    print(f"  ✓ {spec.id} · {len(spec.segments)} segments · target {spec.duration_target_sec:.0f}s")

    if args.validate_only:
        return 0

    ctx = PipelineContext.make(
        spec=spec,
        spec_path=args.spec,
        output_root=args.output,
        dry_run=args.dry_run,
        force=args.force,
    )
    print(f"  work_dir={ctx.work_dir}")

    # Determine which stages to run
    if args.stage != "all":
        to_run = [args.stage]
    elif args.from_stage:
        idx = STAGES.index(args.from_stage)
        to_run = STAGES[idx:]
    else:
        to_run = STAGES[1:]  # skip 'load' — already done

    stage_map = {
        "refine":    refine.refine,
        "artifacts": artifacts.render_artifacts,
        "director":  director.direct,
        "voice":     voice.synthesize,
        "render":    render.render_clips,
        "assemble":  assemble.assemble,
        "publish":   publish.publish,
    }

    for name in to_run:
        if name == "load":
            continue
        fn = stage_map.get(name)
        if fn is None:
            continue
        print(f"→ {name}")
        result = fn(ctx)
        if name == "publish" and isinstance(result, dict):
            print(f"  ✓ published: {result.get('share_url') or result.get('video_path')}")

    # Echo the pipeline log tail
    for line in ctx.log[-12:]:
        print(f"  {line}")

    print(f"\n✅ done: {ctx.final_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
