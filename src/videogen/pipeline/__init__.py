"""Pipeline stages. Each stage is a module with a single entry function.

The VideoSpec flows through:
  load → refine → artifacts → director → voice → render → assemble → publish

Each stage receives a `PipelineContext` and mutates it, rather than returning
a new object every time. Stages are idempotent on re-run when cached outputs
already exist (they skip by default; --force re-runs).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

from videogen.schema import VideoSpec


@dataclass
class PipelineContext:
    spec: VideoSpec
    spec_path: Path                     # absolute path of the source YAML
    work_dir: Path                      # per-run working directory (output/<run_id>/)
    assets_dir: Path                    # where rendered artifact PNGs go
    clips_dir: Path                     # per-segment MP4 clips
    voice_dir: Path                     # per-segment WAV
    final_path: Path                    # final.mp4 target
    srt_path: Path                      # final.srt target
    dry_run: bool = False               # skip TTS / expensive API calls
    force: bool = False                 # re-run even if outputs exist
    log: list[str] = field(default_factory=list)

    @classmethod
    def make(cls, spec: VideoSpec, spec_path: Path, output_root: Path,
             dry_run: bool = False, force: bool = False) -> "PipelineContext":
        work_dir = output_root / spec.id
        work_dir.mkdir(parents=True, exist_ok=True)
        return cls(
            spec=spec,
            spec_path=spec_path.resolve(),
            work_dir=work_dir,
            assets_dir=_mkdir(work_dir / "artifacts"),
            clips_dir=_mkdir(work_dir / "clips"),
            voice_dir=_mkdir(work_dir / "voice"),
            final_path=work_dir / "final.mp4",
            srt_path=work_dir / "final.srt",
            dry_run=dry_run,
            force=force,
        )


def _mkdir(p: Path) -> Path:
    p.mkdir(parents=True, exist_ok=True)
    return p
