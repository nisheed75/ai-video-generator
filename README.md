# videogen

Generate engaging Loom-style product-launch videos from a declarative YAML spec.

You write the **words you want to say** and list the **artifacts** you want to show (Slack messages, PRs, screenshots, code, terminal sessions, charts). The pipeline produces a narrated, captioned, music-bedded MP4 that's ready to share.

## Quickstart

```bash
# 1. Install
pip install -e ".[all]"
playwright install chromium
brew install ffmpeg            # macOS

# 2. Validate the example
videogen examples/feature-launch.yaml --validate-only

# 3. Dry-run (no API keys needed — silent video, captions only)
videogen examples/feature-launch.yaml --dry-run

# 4. Real render — works out of the box with free Microsoft Edge TTS
videogen examples/feature-launch.yaml

# Optional: set ANTHROPIC_API_KEY for script polish, or OPENAI_API_KEY to switch TTS providers
```

Output lands in `output/<spec.id>/final.mp4` with an `.srt` sidecar.

## What is a VideoSpec?

See [spec/video-spec.md](spec/video-spec.md). Two levels:

- **`VideoSpec`** — audience, tone, narrator, brand, music, publishing target
- **`SegmentSpec[]`** — ordered beats of the video, each with a `kind` (what visual) and a `script` (verbatim narration)

The `kind` enum is closed; each kind maps to a renderer:

| kind                 | visual                                           |
| -------------------- | ------------------------------------------------ |
| `title_card`         | full-screen headline + subhead                   |
| `screenshot`         | static PNG with zoom + annotations               |
| `screen_recording`   | clipped MP4 with zoom cues                       |
| `artifact_showcase`  | Slack / PR / Jira / quote / doc card             |
| `terminal`           | faux-terminal                                    |
| `code_walkthrough`   | syntax-highlighted with per-line focus           |
| `diagram`            | mermaid                                          |
| `chart`              | line / bar / metric (matplotlib)                 |
| `split_view`         | two sub-contents side-by-side                    |
| `cta`                | link + QR + action                               |
| `custom`             | escape valve                                     |

## The pipeline

```
load → refine → artifacts → director → voice → render → assemble → publish
```

Each stage is a module in [src/videogen/pipeline/](src/videogen/pipeline/). Run them individually:

```bash
videogen examples/feature-launch.yaml --stage artifacts       # just re-render artifacts
videogen examples/feature-launch.yaml --from-stage render     # re-render clips onward
videogen examples/feature-launch.yaml --force                 # invalidate caches
```

- **load** — parse YAML, validate against Pydantic schema, surface warnings (word-count vs duration, missing assets, etc.)
- **refine** — Claude polishes each segment's script for pace/tone. Skipped if no `ANTHROPIC_API_KEY`.
- **artifacts** — render HTML templates via Playwright → PNG; charts via matplotlib; mermaid via `mermaid.ink`
- **director** — fills in camera motion, transitions, overlay timing, music density
- **voice** — TTS each segment. **Default: free Microsoft Edge TTS** (neural voices, no API key). Optional fallbacks: OpenAI `tts-1-hd`, ElevenLabs, macOS `say`, silent in dry-run. Override in the spec with `narrator.provider: edge | openai | elevenlabs`.
- **render** — per-segment MP4 with camera motion, overlays, voice-over. Captions are **not** burned into the video; they're delivered as an `.srt` sidecar (players can toggle them on).
- **assemble** — concatenate with transitions, overlay music bed with ducking, write `final.mp4` + `.srt`
- **publish** — save locally by default; uploads to Loom when `LOOM_API_KEY` is set

## Authoring a new video

1. Copy `examples/feature-launch.yaml` → `examples/my-launch.yaml`
2. Edit `segments[]`: write the words you want to say, pick a `kind`, fill in `content`
3. Run `videogen examples/my-launch.yaml --validate-only` — fix any warnings
4. Run `videogen examples/my-launch.yaml --dry-run` to see timing/visuals without burning API calls
5. Add `OPENAI_API_KEY` and run without `--dry-run` for the real render

## Environment variables

| var                  | purpose                                                  |
| -------------------- | -------------------------------------------------------- |
| _(none required)_    | Edge TTS (default) works offline-ish with no keys        |
| `OPENAI_API_KEY`     | switch TTS provider to OpenAI `tts-1-hd`                 |
| `ELEVEN_API_KEY`     | switch TTS provider to ElevenLabs                        |
| `ANTHROPIC_API_KEY`  | enable the refine stage (Claude polishes each script)    |
| `LOOM_API_KEY`       | Loom upload (enterprise workspace token)                 |

## Example: real-time collaboration launch

[examples/feature-launch.yaml](examples/feature-launch.yaml) — a ~75s customer-facing launch video for a real-time collaboration feature. Exercises the core `kind`s (title card, Slack artifact, split-view before/after, PR artifact, quote, chart, CTA with QR). Rendered output lives at [output/feature-launch-realtime-collab/final.mp4](output/feature-launch-realtime-collab/final.mp4).

## License

MIT — see [LICENSE](LICENSE).

## Design decisions

Locked in [spec/video-spec.md](spec/video-spec.md):

- **Two levels** (Video → Segment). No nested scenes.
- **Closed `kind` enum + `custom` escape.** Each kind has a renderer.
- **Narration is word-for-word.** `script: string` is what the TTS says.
- **Narrator-only; no webcam.** Picture-in-picture is future work.
- **AI director, authored script.** Authors write words + pick artifacts; the director decides visual cadence.
- **YAML authoring, Pydantic validation.** Strict mode — unknown fields error at load.

## Status

v0.1. The schema is stable; the renderer is functional. Rough edges:

- Mermaid rendering uses the public `mermaid.ink` service. Offline = placeholder.
- Loom upload requires an enterprise workspace token. Most users will stay on `publisher: local` for v1.
- Music library isn't bundled — drop MP3s into `assets/music/` and reference by filename.
