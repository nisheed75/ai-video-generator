"""Pydantic schema for VideoSpec.

Source of truth: spec/video-spec.md. Keep in sync.
"""

from __future__ import annotations

import uuid
from pathlib import Path
from typing import Annotated, Literal, Union

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


# ── Primitive types ─────────────────────────────────────────────────────────


class BBox(BaseModel):
    model_config = ConfigDict(extra="forbid")
    x: float = Field(ge=0, le=1)
    y: float = Field(ge=0, le=1)
    w: float = Field(gt=0, le=1)
    h: float = Field(gt=0, le=1)


class ZoomCue(BaseModel):
    model_config = ConfigDict(extra="forbid")
    at_ms: int = Field(ge=0)
    to: BBox
    duration_ms: int = Field(gt=0)


class Annotation(BaseModel):
    model_config = ConfigDict(extra="forbid")
    type: Literal["arrow", "box", "label", "blur"]
    at: BBox
    text: str | None = None
    at_sec: float | None = Field(default=None, ge=0)
    duration_sec: float | None = Field(default=None, gt=0)


class Reaction(BaseModel):
    model_config = ConfigDict(extra="forbid")
    emoji: str
    count: int = Field(ge=1)


# ── Artifacts (discriminated on `type`) ──────────────────────────────────────


class ArtifactSlack(BaseModel):
    model_config = ConfigDict(extra="forbid")
    type: Literal["slack_message"]
    channel: str
    author: str
    avatar: str | None = None
    text: str
    ts: str | None = None  # "2:43 PM"
    reactions: list[Reaction] | None = None


class ArtifactPR(BaseModel):
    model_config = ConfigDict(extra="forbid")
    type: Literal["github_pr"]
    repo: str
    number: int
    title: str
    author: str
    status: Literal["open", "merged", "draft", "closed"]
    body_excerpt: str | None = None


class ArtifactJira(BaseModel):
    model_config = ConfigDict(extra="forbid")
    type: Literal["jira_ticket"]
    key: str
    title: str
    status: str
    assignee: str | None = None


class ArtifactQuote(BaseModel):
    model_config = ConfigDict(extra="forbid")
    type: Literal["quote"]
    author: str
    author_title: str | None = None
    text: str
    source: str | None = None


class ArtifactDoc(BaseModel):
    model_config = ConfigDict(extra="forbid")
    type: Literal["doc_excerpt"]
    source: str
    title: str | None = None
    text: str
    url: str | None = None


class ArtifactImage(BaseModel):
    model_config = ConfigDict(extra="forbid")
    type: Literal["image"]
    path: str
    caption: str | None = None


Artifact = Annotated[
    Union[
        ArtifactSlack,
        ArtifactPR,
        ArtifactJira,
        ArtifactQuote,
        ArtifactDoc,
        ArtifactImage,
    ],
    Field(discriminator="type"),
]


# ── Overlay + camera ────────────────────────────────────────────────────────


class Overlay(BaseModel):
    model_config = ConfigDict(extra="forbid")
    type: Literal["caption_forced", "lower_third", "arrow", "highlight_box", "badge"]
    at_sec: float | None = Field(default=None, ge=0)
    duration_sec: float | None = Field(default=None, gt=0)
    payload: dict = Field(default_factory=dict)


class CameraHint(BaseModel):
    model_config = ConfigDict(extra="forbid")
    motion: Literal[
        "static", "ken_burns", "push_in", "pull_out", "pan_right", "pan_left"
    ] = "static"
    intensity: Literal["subtle", "medium", "strong"] = "subtle"


class TerminalLine(BaseModel):
    model_config = ConfigDict(extra="forbid")
    kind: Literal["prompt", "output", "comment"]
    text: str
    delay_ms: int = 0  # pause before line appears
    type_ms_per_char: int | None = None  # per-char typing speed for "prompt"


class MusicCue(BaseModel):
    model_config = ConfigDict(extra="forbid")
    track: str  # name of file in assets/music/ (without extension) OR path
    ducking_db: float = -18.0
    volume_db: float = -22.0


# ── Segment content (discriminated on `kind`) ────────────────────────────────


class ContentTitleCard(BaseModel):
    model_config = ConfigDict(extra="forbid")
    kind: Literal["title_card"]
    headline: str
    subhead: str | None = None
    eyebrow: str | None = None


class ContentScreenshot(BaseModel):
    model_config = ConfigDict(extra="forbid")
    kind: Literal["screenshot"]
    image_path: str
    focus: BBox | None = None
    annotations: list[Annotation] | None = None


class ContentScreenRecording(BaseModel):
    model_config = ConfigDict(extra="forbid")
    kind: Literal["screen_recording"]
    video_path: str
    clip: dict | None = None  # {start_ms, end_ms}
    cues: list[ZoomCue] | None = None


class ContentArtifactShowcase(BaseModel):
    model_config = ConfigDict(extra="forbid")
    kind: Literal["artifact_showcase"]
    artifact: Artifact


class ContentTerminal(BaseModel):
    model_config = ConfigDict(extra="forbid")
    kind: Literal["terminal"]
    lines: list[TerminalLine]
    prompt: str = "$ "
    theme: Literal["dark", "light"] = "dark"


class ContentCodeWalkthrough(BaseModel):
    model_config = ConfigDict(extra="forbid")
    kind: Literal["code_walkthrough"]
    code: str
    language: str
    focus_lines: list[list[int]] | None = None  # [[start, end], ...]


class ContentDiagram(BaseModel):
    model_config = ConfigDict(extra="forbid")
    kind: Literal["diagram"]
    source: str
    format: Literal["mermaid", "svg_path"]


class ContentChart(BaseModel):
    model_config = ConfigDict(extra="forbid")
    kind: Literal["chart"]
    data_path: str
    chart_type: Literal["line", "bar", "metric"]
    title: str | None = None


class ContentCta(BaseModel):
    model_config = ConfigDict(extra="forbid")
    kind: Literal["cta"]
    headline: str
    url: str | None = None
    qr: bool = False
    button_text: str | None = None


class ContentCustom(BaseModel):
    model_config = ConfigDict(extra="forbid")
    kind: Literal["custom"]
    notes: str
    assets: list[str] | None = None


# split_view is recursive — forward-referenced below
SegmentContent = Annotated[
    Union[
        ContentTitleCard,
        ContentScreenshot,
        ContentScreenRecording,
        ContentArtifactShowcase,
        ContentTerminal,
        ContentCodeWalkthrough,
        ContentDiagram,
        ContentChart,
        ContentCta,
        ContentCustom,
        "ContentSplitView",
    ],
    Field(discriminator="kind"),
]


class ContentSplitView(BaseModel):
    model_config = ConfigDict(extra="forbid")
    kind: Literal["split_view"]
    left: SegmentContent
    right: SegmentContent
    ratio: float = Field(default=0.5, gt=0, lt=1)


# ── SegmentSpec ─────────────────────────────────────────────────────────────


SegmentTag = Literal[
    "HOOK", "CONTEXT", "DEMO", "BENEFIT", "PROOF", "CTA", "OUTRO"
]


class SegmentSpec(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
    uid: str = Field(default_factory=lambda: str(uuid.uuid4()))

    tag: SegmentTag
    kind: Literal[
        "title_card",
        "screenshot",
        "screen_recording",
        "artifact_showcase",
        "terminal",
        "code_walkthrough",
        "diagram",
        "chart",
        "split_view",
        "cta",
        "custom",
    ]

    duration_sec: float = Field(gt=0)

    script: str
    speaker_notes: str | None = None

    content: SegmentContent

    overlays: list[Overlay] | None = None
    music_cue: MusicCue | None = None
    transition_out: Literal["cut", "fade", "wipe", "zoom"] = "cut"

    pacing: Literal["slow", "medium", "fast"] | None = None
    camera: CameraHint | None = None

    # ── derived fields (filled in by director stage) ──
    direction: dict | None = None  # director output; not authored

    @model_validator(mode="after")
    def _content_kind_matches(self) -> "SegmentSpec":
        if self.content.kind != self.kind:
            raise ValueError(
                f"segment '{self.id}': content.kind='{self.content.kind}' "
                f"must equal kind='{self.kind}'"
            )
        return self

    @field_validator("id")
    @classmethod
    def _id_slug(cls, v: str) -> str:
        if not v or any(c.isspace() for c in v):
            raise ValueError(f"segment id must be a slug, got: {v!r}")
        return v


# ── VideoSpec ───────────────────────────────────────────────────────────────


class Narrator(BaseModel):
    model_config = ConfigDict(extra="forbid")
    voice: str = "nova"
    style: str | None = None
    wpm: int = Field(default=155, gt=60, lt=260)
    provider: Literal["edge", "openai", "elevenlabs"] = "edge"


class Brand(BaseModel):
    model_config = ConfigDict(extra="forbid")
    primary_color: str = "#1E40AF"
    accent_color: str = "#F59E0B"
    logo_path: str | None = None
    captions_font: str = "Inter"
    background_color: str = "#0B1220"


class Sharing(BaseModel):
    model_config = ConfigDict(extra="forbid")
    publisher: Literal["local", "loom"] = "local"
    loom_workspace_id: str | None = None
    visibility: Literal["team", "org", "public"] | None = None


class VideoSpec(BaseModel):
    model_config = ConfigDict(extra="forbid")

    spec_version: Literal["0.1"]
    id: str
    uid: str = Field(default_factory=lambda: str(uuid.uuid4()))
    title: str
    audience: Literal["internal", "company", "customers", "public"]
    tone: Literal["casual", "polished", "hype", "technical"]
    duration_target_sec: float = Field(gt=0)

    narrator: Narrator = Field(default_factory=Narrator)
    brand: Brand = Field(default_factory=Brand)
    default_music: MusicCue | None = None
    sharing: Sharing = Field(default_factory=Sharing)

    thumbnail_path: str | None = None
    tags: list[str] | None = None

    segments: list[SegmentSpec] = Field(min_length=1)

    @model_validator(mode="after")
    def _segment_ids_unique(self) -> "VideoSpec":
        ids = [s.id for s in self.segments]
        if len(set(ids)) != len(ids):
            dupes = {x for x in ids if ids.count(x) > 1}
            raise ValueError(f"duplicate segment ids: {sorted(dupes)}")
        return self

    def validate_asset_paths(self, base_dir: Path) -> list[str]:
        """Return list of missing asset paths; caller decides fatal vs warn."""
        missing: list[str] = []

        def check(rel: str) -> None:
            p = (base_dir / rel).resolve()
            if not p.exists():
                missing.append(str(p))

        if self.brand.logo_path:
            check(self.brand.logo_path)
        if self.thumbnail_path:
            check(self.thumbnail_path)
        for seg in self.segments:
            c = seg.content
            if isinstance(c, ContentScreenshot):
                check(c.image_path)
            elif isinstance(c, ContentScreenRecording):
                check(c.video_path)
            elif isinstance(c, ContentChart):
                check(c.data_path)
            elif isinstance(c, ContentArtifactShowcase):
                art = c.artifact
                if isinstance(art, ArtifactImage):
                    check(art.path)
        return missing


# Resolve forward reference (Pydantic v2)
ContentSplitView.model_rebuild()
SegmentSpec.model_rebuild()
VideoSpec.model_rebuild()
