# VideoSpec — a scripted product communication video

**Status:** v0.1 (stable).

A `VideoSpec` describes one end-to-end video: a Loom-style, narrator-driven explainer intended for async broadcast to teammates, the wider company, customers, or the public.

The runtime (in `src/videogen/pipeline`) consumes a `VideoSpec` and emits an MP4 + SRT + optional share link. The spec is the source of truth; the renderer is deterministic-ish (AI choices are seeded).

## Two levels

- **`VideoSpec`** — the video as a whole. Audience, tone, narrator voice, brand, music defaults, publishing target.
- **`SegmentSpec[]`** — ordered beats of the video. Each segment is one narration chunk over one primary visual.

Authors write YAML. The loader validates against the Pydantic schema in [src/videogen/schema.py](../src/videogen/schema.py). Unknown fields are rejected (strict mode).

## Core shape

```yaml
spec_version: "0.1"
id: "feature-launch-realtime-collab"
title: "Real-time collaboration is now live"
audience: customers        # internal | company | customers | public
tone: polished             # casual | polished | hype | technical
duration_target_sec: 75    # renderer paces toward this
narrator:
  voice: "nova"            # maps to en-US-AvaNeural on edge; see pipeline/voice.py
  style: "warm, confident, measured"
  wpm: 155                 # narration pace
  provider: edge           # edge (default, free) | openai | elevenlabs
brand:
  primary_color: "#1E40AF"
  accent_color: "#F59E0B"
  captions_font: "Inter"
default_music:
  track: "uplifting-corporate"
  ducking_db: -18
sharing:
  publisher: "local"       # local | loom
segments:
  - id: hook
    ...
```

## SegmentSpec

```ts
interface SegmentSpec {
  // Identity
  id: string;                       // slug unique within VideoSpec (e.g. "hook", "demo-promotion")
  uid?: string;                     // uuid; assigned on save

  // Beat
  tag: SegmentTag;                  // HOOK | CONTEXT | DEMO | BENEFIT | PROOF | CTA | OUTRO
  kind: SegmentKind;                // drives `content` shape; see below

  // Timing
  duration_sec: number;             // target duration; renderer pads/trims narration to fit

  // Words
  script: string;                   // verbatim narration (what the TTS says)
  speaker_notes?: string;           // author-only; not rendered

  // Visual payload (discriminated on kind)
  content: SegmentContent;

  // Optional layers on top
  overlays?: Overlay[];             // captions_forced_text, lower_third, arrow, highlight, badge
  music_cue?: MusicCue;             // overrides VideoSpec.default_music
  transition_out?: "cut" | "fade" | "wipe" | "zoom";

  // Director hints (optional; director fills in defaults)
  pacing?: "slow" | "medium" | "fast";
  camera?: CameraHint;              // see below
}

type SegmentTag =
  | "HOOK"       // first 5s; grab attention
  | "CONTEXT"    // set the stage
  | "DEMO"       // show the thing in action
  | "BENEFIT"    // why it matters
  | "PROOF"      // metric, quote, screenshot evidence
  | "CTA"        // link, QR, action
  | "OUTRO";     // wrap
```

### `SegmentKind` — closed enum

Each kind maps to one visual renderer in `pipeline/render.py`. Adding a kind means adding a renderer.

| kind                 | visual                                           | typical use                        |
| -------------------- | ------------------------------------------------ | ---------------------------------- |
| `title_card`         | full-screen headline + subhead on brand bg       | opener, section dividers           |
| `screenshot`         | static PNG with optional zoom + annotations      | product UI still                   |
| `screen_recording`   | clipped MP4 with zoom/pan cues                   | user flow                          |
| `artifact_showcase`  | rendered HTML card (Slack / PR / Jira / quote)   | "someone said X", PR merged, etc.  |
| `terminal`           | faux-terminal with typing animation              | CLI demos                          |
| `code_walkthrough`   | syntax-highlighted code with per-line focus      | "here's how it works"              |
| `diagram`            | mermaid / rendered SVG                           | architecture, flow                 |
| `chart`              | data viz (line / bar / metric)                   | proof, metrics                     |
| `split_view`         | two sub-contents side-by-side                    | compare, before/after              |
| `cta`                | link + QR + action headline                      | closer                             |
| `custom`             | free-form assets + notes; renderer fallback      | prototyping escape valve           |

### `SegmentContent` — discriminated union

```ts
type SegmentContent =
  | { kind: "title_card"; headline: string; subhead?: string; eyebrow?: string }
  | { kind: "screenshot"; image_path: string; focus?: BBox; annotations?: Annotation[] }
  | { kind: "screen_recording"; video_path: string; clip?: { start_ms: number; end_ms: number }; cues?: ZoomCue[] }
  | { kind: "artifact_showcase"; artifact: Artifact }
  | { kind: "terminal"; lines: TerminalLine[]; prompt?: string; theme?: "dark" | "light" }
  | { kind: "code_walkthrough"; code: string; language: string; focus_lines?: number[][] }
  | { kind: "diagram"; source: string; format: "mermaid" | "svg_path" }
  | { kind: "chart"; data_path: string; chart_type: "line" | "bar" | "metric"; title?: string }
  | { kind: "split_view"; left: SegmentContent; right: SegmentContent; ratio?: number }
  | { kind: "cta"; headline: string; url?: string; qr?: boolean; button_text?: string }
  | { kind: "custom"; notes: string; assets?: string[] };
```

### Artifacts (the "workplace artifacts" primitive)

```ts
type Artifact =
  | { type: "slack_message"; channel: string; author: string; avatar?: string; text: string; ts?: string; reactions?: Reaction[] }
  | { type: "github_pr"; repo: string; number: number; title: string; author: string; status: "open"|"merged"|"draft"; body_excerpt?: string }
  | { type: "jira_ticket"; key: string; title: string; status: string; assignee?: string }
  | { type: "quote"; author: string; author_title?: string; text: string; source?: string }
  | { type: "doc_excerpt"; source: string; title?: string; text: string; url?: string }
  | { type: "image"; path: string; caption?: string };
```

Artifacts are rendered as branded HTML cards → screenshot → used as a visual. Templates live in `src/videogen/templates/`.

### Overlays, camera, cues

```ts
interface Overlay {
  type: "caption_forced" | "lower_third" | "arrow" | "highlight_box" | "badge";
  at_sec?: number;              // when to show (default: segment start)
  duration_sec?: number;        // how long (default: segment end)
  payload: unknown;             // type-specific
}

interface CameraHint {
  motion: "static" | "ken_burns" | "push_in" | "pull_out" | "pan_right" | "pan_left";
  intensity?: "subtle" | "medium" | "strong";
}

interface ZoomCue { at_ms: number; to: BBox; duration_ms: number; }

interface Annotation {
  type: "arrow" | "box" | "label" | "blur";
  at: BBox;
  text?: string;
  at_sec?: number;
  duration_sec?: number;
}

type BBox = { x: number; y: number; w: number; h: number }; // normalized 0..1
```

## VideoSpec — top-level fields

```ts
interface VideoSpec {
  spec_version: "0.1";
  id: string;                 // slug
  uid?: string;               // uuid
  title: string;
  audience: "internal" | "company" | "customers" | "public";
  tone: "casual" | "polished" | "hype" | "technical";
  duration_target_sec: number;
  narrator: { voice: string; style?: string; wpm?: number; provider?: "edge"|"openai"|"elevenlabs" };
  brand: { primary_color: string; accent_color: string; captions_font?: string };
  default_music?: MusicCue;
  sharing: { publisher: "local" | "loom"; loom_workspace_id?: string; visibility?: "team"|"org"|"public" };
  segments: SegmentSpec[];
  // optional global metadata
  thumbnail_path?: string;
  tags?: string[];
}

interface MusicCue { track: string; ducking_db?: number; volume_db?: number; }
```

## Validation rules

1. `SegmentSpec.content.kind` MUST equal `SegmentSpec.kind`.
2. `SegmentSpec.id` MUST be unique within the parent `VideoSpec`.
3. `duration_sec > 0`; sum of segment durations SHOULD be within ±20% of `duration_target_sec` (soft warning).
4. `script` word count SHOULD be within narrator pace × duration (warning if it overflows — renderer will speed up, but past +25% it gets uncanny).
5. `kind: "screenshot" | "screen_recording"` — `image_path` / `video_path` MUST exist on disk at load time.
6. `kind: "chart"` — `data_path` MUST be a readable CSV/JSON.
7. `tag` → `kind` compatibility (soft warning):
   - `HOOK`  → {`title_card`, `artifact_showcase`, `screenshot`}
   - `CONTEXT` → any except `cta`
   - `DEMO` → {`screen_recording`, `terminal`, `code_walkthrough`, `screenshot`, `split_view`, `diagram`}
   - `BENEFIT` → {`title_card`, `split_view`, `chart`}
   - `PROOF` → {`chart`, `artifact_showcase`, `quote`}
   - `CTA` / `OUTRO` → {`cta`, `title_card`}
8. Exactly one `tag: "HOOK"` SHOULD appear, and SHOULD be segment index 0.
9. Exactly one `tag: "CTA"` or `tag: "OUTRO"` SHOULD be the last segment.

## The pipeline (the "swarm")

Each stage is a specialized module in `src/videogen/pipeline/`. Stages run sequentially; per-segment work inside a stage runs concurrently.

1. **load.py** — parse + validate YAML against the Pydantic schema, resolve asset paths.
2. **refine.py** — Claude polishes `script` per segment for tone/pace (respecting `narrator.wpm` and `duration_sec`).
3. **artifacts.py** — for any `artifact_showcase`, render HTML template → Playwright screenshot → PNG.
4. **director.py** — Claude emits per-segment direction: camera motion, zoom cues, overlay timing, music density. Output is added to the segment as derived fields.
5. **voice.py** — TTS each segment's `script` → per-segment WAV. Measures actual duration.
6. **render.py** — per-segment MP4 clips. Visual renderer dispatches on `content.kind`; applies camera + overlays; muxes voice.
7. **assemble.py** — concatenate clips with transitions, overlay music bed with ducking, emit `.srt` sidecar (captions are not burned into the video).
8. **publish.py** — save MP4+SRT to `output/<spec.id>/`, optionally upload to Loom, return share info.

## Worked example

See [examples/feature-launch.yaml](../examples/feature-launch.yaml) — a ~75s customer-facing launch for a real-time collaboration feature. Exercises the core kinds (title card, Slack artifact, split-view before/after, PR artifact, quote, chart, CTA with QR). Rendered output is checked in at [output/feature-launch-realtime-collab/final.mp4](../output/feature-launch-realtime-collab/final.mp4).

## Decisions (locked)

1. **Two levels (Video → Segment), not three.** No nested scenes inside segments. If you need more structure, split into more segments.
2. **Closed `kind` enum + `custom` escape.** New kinds require a new renderer.
3. **Narration is word-for-word.** The `script` string is what the TTS says. No bullets-and-improvise mode in v1.
4. **Narrator-only; no webcam.** Keeps the pipeline deterministic. Webcam overlay is a future kind.
5. **AI director, authored script.** Authors write words and pick artifacts; the director decides visual cadence. This is the "Loom-like ease" compromise.
6. **YAML authoring, Pydantic validation.** Strict mode — unknown fields error at load.

## Deferred

- Webcam / talking-head overlay (picture-in-picture).
- Multi-narrator / dialogue segments.
- Automatic live-fetch artifacts (point at a Slack URL and fetch). v1 expects inline data.
- Interactive segments (branching narratives).
- i18n / multi-locale scripts.
- Real-time preview server.
