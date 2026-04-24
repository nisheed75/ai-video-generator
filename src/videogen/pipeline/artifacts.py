"""Stage 3: render artifact cards (and other HTML-backed visuals) to PNG.

Uses Jinja2 + Playwright. Playwright is launched once, reused across segments.

Also renders:
 - title_card, cta, terminal, code_walkthrough   (HTML → PNG)
 - chart                                         (matplotlib → PNG)
 - diagram (mermaid)                             (mermaid.ink API or local CLI fallback → PNG)

Outputs land in ctx.assets_dir/<segment_id>.png and the path is stashed on
each segment as segment._visual_path (not part of the schema — internal state).
"""

from __future__ import annotations

import base64
import hashlib
import urllib.parse
import urllib.request
from pathlib import Path

from jinja2 import Environment, FileSystemLoader, select_autoescape

from videogen.pipeline import PipelineContext
from videogen.schema import (
    ContentArtifactShowcase,
    ContentChart,
    ContentCodeWalkthrough,
    ContentCta,
    ContentDiagram,
    ContentScreenshot,
    ContentScreenRecording,
    ContentSplitView,
    ContentTerminal,
    ContentTitleCard,
    SegmentSpec,
)

TEMPLATES_DIR = Path(__file__).parent.parent / "templates"

CANVAS_W = 1920
CANVAS_H = 1080


def _jenv() -> Environment:
    return Environment(
        loader=FileSystemLoader(str(TEMPLATES_DIR)),
        autoescape=select_autoescape(["html"]),
    )


def render_artifacts(ctx: PipelineContext) -> None:
    env = _jenv()
    playwright_page = _open_playwright_page()

    try:
        for seg in ctx.spec.segments:
            out = ctx.assets_dir / f"{seg.id}.png"
            if out.exists() and not ctx.force:
                setattr(seg, "_visual_path", out)
                continue

            path = _render_one(ctx, seg, env, playwright_page, out)
            setattr(seg, "_visual_path", path)
            ctx.log.append(f"artifacts[{seg.id}]: {path}")
    finally:
        _close_playwright_page(playwright_page)


def _render_one(
    ctx: PipelineContext,
    seg: SegmentSpec,
    env: Environment,
    page,
    out: Path,
) -> Path:
    c = seg.content
    brand = ctx.spec.brand

    # 1) Direct-pass visuals (already an image/video on disk)
    if isinstance(c, ContentScreenshot):
        return _resolve(ctx, c.image_path)
    if isinstance(c, ContentScreenRecording):
        return _resolve(ctx, c.video_path)

    # 2) HTML-templated visuals
    if isinstance(c, ContentTitleCard):
        html = env.get_template("title_card.html").render(content=c, brand=brand)
        return _html_to_png(page, html, out)

    if isinstance(c, ContentTerminal):
        html = env.get_template("terminal.html").render(content=c, brand=brand)
        return _html_to_png(page, html, out)

    if isinstance(c, ContentCta):
        qr_svg = _qr_svg(c.url) if c.qr and c.url else ""
        html = env.get_template("cta.html").render(content=c, brand=brand, qr_svg=qr_svg)
        return _html_to_png(page, html, out)

    if isinstance(c, ContentCodeWalkthrough):
        highlighted, css = _pygmentize(c.code, c.language)
        html = env.get_template("code_walkthrough.html").render(
            highlighted=highlighted,
            pygments_css=css,
            filename=f"{seg.id}.{_ext_for(c.language)}",
            brand=brand,
        )
        return _html_to_png(page, html, out)

    if isinstance(c, ContentArtifactShowcase):
        tpl_name = {
            "slack_message": "slack_message.html",
            "github_pr":     "github_pr.html",
            "jira_ticket":   "jira_ticket.html",
            "quote":         "quote.html",
            "doc_excerpt":   "doc_excerpt.html",
        }.get(c.artifact.type)
        if not tpl_name:
            # ArtifactImage → pass through
            if c.artifact.type == "image":
                return _resolve(ctx, c.artifact.path)
            raise ValueError(f"no template for artifact type {c.artifact.type}")
        html = env.get_template(tpl_name).render(artifact=c.artifact, brand=brand)
        return _html_to_png(page, html, out)

    # 3) Diagram (mermaid)
    if isinstance(c, ContentDiagram):
        if c.format == "mermaid":
            return _mermaid_to_png(c.source, out)
        else:
            return _resolve(ctx, c.source)

    # 4) Chart — matplotlib
    if isinstance(c, ContentChart):
        return _chart_to_png(ctx, c, out)

    # 5) Split view — compose two halves
    if isinstance(c, ContentSplitView):
        left = _compose_sub(ctx, seg.id + "_L", c.left, env, page)
        right = _compose_sub(ctx, seg.id + "_R", c.right, env, page)
        return _compose_split(left, right, c.ratio, out)

    # 6) custom — placeholder
    return _placeholder_png(f"[{seg.kind}]", out, brand)


def _compose_sub(ctx, sid, sub_content, env, page) -> Path:
    # Recurse but keep sub-assets side-by-side. Minimal: wrap in a fake segment.
    from types import SimpleNamespace
    fake = SimpleNamespace(id=sid, content=sub_content, kind=sub_content.kind)
    return _render_one(ctx, fake, env, page, ctx.assets_dir / f"{sid}.png")  # type: ignore[arg-type]


# ── Playwright helpers ──────────────────────────────────────────────────────


def _open_playwright_page():
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        return None
    pw = sync_playwright().start()
    browser = pw.chromium.launch()
    ctx = browser.new_context(viewport={"width": CANVAS_W, "height": CANVAS_H},
                              device_scale_factor=1)
    page = ctx.new_page()
    # Stash handles for cleanup
    page._pw_handle = pw                    # type: ignore[attr-defined]
    page._pw_browser = browser              # type: ignore[attr-defined]
    return page


def _close_playwright_page(page) -> None:
    if page is None:
        return
    try:
        page._pw_browser.close()           # type: ignore[attr-defined]
        page._pw_handle.stop()             # type: ignore[attr-defined]
    except Exception:
        pass


def _html_to_png(page, html: str, out: Path) -> Path:
    if page is None:
        # Playwright unavailable — write a stub PNG with text hash so downstream runs
        return _placeholder_png("[playwright not installed]", out, None)
    page.set_content(html, wait_until="load")
    page.screenshot(path=str(out), full_page=False, clip={"x": 0, "y": 0, "width": CANVAS_W, "height": CANVAS_H})
    return out


# ── Chart via matplotlib ────────────────────────────────────────────────────


def _chart_to_png(ctx: PipelineContext, c: ContentChart, out: Path) -> Path:
    import csv

    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    data_path = (ctx.spec_path.parent / c.data_path).resolve()
    rows: list[dict] = []
    with open(data_path) as f:
        reader = csv.DictReader(f)
        rows = list(reader)

    fig, ax = plt.subplots(figsize=(19.2, 10.8), dpi=100)
    fig.patch.set_facecolor(ctx.spec.brand.background_color)
    ax.set_facecolor(ctx.spec.brand.background_color)

    if c.chart_type == "line":
        x_key = list(rows[0].keys())[0]
        series_keys = list(rows[0].keys())[1:]
        x = [float(r[x_key]) for r in rows]
        palette = ["#F59E0B", "#60A5FA", "#10B981", "#EF4444", "#A78BFA"]
        for i, k in enumerate(series_keys):
            ax.plot(x, [float(r[k]) for r in rows], label=k, linewidth=4, color=palette[i % len(palette)])
        # threshold line at 0.85 (inferred default)
        ax.axhline(y=0.85, color="#94A3B8", linestyle="--", linewidth=2, alpha=0.7, label="threshold 0.85")
        ax.legend(fontsize=20, loc="lower right", facecolor="#111827", edgecolor="#334155", labelcolor="white")
    elif c.chart_type == "bar":
        keys = list(rows[0].keys())
        xk, yk = keys[0], keys[1]
        labels = [r[xk] for r in rows]
        values = [float(r[yk]) for r in rows]
        ax.bar(labels, values, color="#F59E0B")
    elif c.chart_type == "metric":
        keys = list(rows[0].keys())
        val = rows[0][keys[0]]
        ax.text(0.5, 0.5, val, ha="center", va="center", fontsize=220, color="#F59E0B", fontweight="bold",
                transform=ax.transAxes)
        ax.axis("off")

    if c.title and c.chart_type != "metric":
        ax.set_title(c.title, fontsize=36, color="white", pad=30, fontweight="bold")

    if c.chart_type != "metric":
        ax.tick_params(colors="white", labelsize=18)
        for spine in ax.spines.values():
            spine.set_color("#334155")
        ax.grid(True, color="#1F2937", linewidth=1)

    fig.tight_layout()
    fig.savefig(out, dpi=100, facecolor=ctx.spec.brand.background_color, bbox_inches="tight", pad_inches=0.5)
    plt.close(fig)
    return out


# ── Mermaid → PNG via mermaid.ink (public render service) ───────────────────


def _mermaid_to_png(source: str, out: Path) -> Path:
    """Render a mermaid diagram to PNG.

    Priority:
      1. Local `mmdc` (mermaid-cli) if installed — fully offline, best quality
      2. mermaid.ink public endpoint with a browser user-agent
      3. Placeholder with the raw source as text (so the video still builds)
    """
    # 1) Local mmdc
    import shutil as _sh
    import subprocess
    if _sh.which("mmdc"):
        try:
            src_file = out.with_suffix(".mmd")
            src_file.write_text(source)
            subprocess.run(
                ["mmdc", "-i", str(src_file), "-o", str(out),
                 "-b", "#0B1220", "-w", "1600"],
                check=True, capture_output=True, timeout=30,
            )
            src_file.unlink(missing_ok=True)
            return out
        except Exception:
            pass

    # 2) mermaid.ink with a real user-agent
    try:
        encoded = base64.urlsafe_b64encode(source.encode()).decode()
        url = f"https://mermaid.ink/img/{encoded}?type=png&bgColor=0B1220&width=1600"
        req = urllib.request.Request(url, headers={
            "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15 "
                          "(KHTML, like Gecko) Version/17.0 Safari/605.1.15",
            "Accept": "image/png,image/*,*/*;q=0.8",
        })
        with urllib.request.urlopen(req, timeout=20) as resp:
            data = resp.read()
        out.write_bytes(data)
        return out
    except Exception as e:
        return _placeholder_png(
            f"[diagram render failed: {type(e).__name__}]\ninstall mermaid-cli for offline: npm i -g @mermaid-js/mermaid-cli",
            out, None,
        )


# ── Syntax highlighting via Pygments ────────────────────────────────────────


def _pygmentize(code: str, language: str) -> tuple[str, str]:
    try:
        from pygments import highlight
        from pygments.formatters import HtmlFormatter
        from pygments.lexers import get_lexer_by_name
    except ImportError:
        return (f"<pre>{code}</pre>", "")

    try:
        lexer = get_lexer_by_name(language)
    except Exception:
        from pygments.lexers import TextLexer
        lexer = TextLexer()

    formatter = HtmlFormatter(style="monokai", nowrap=False, cssclass="hl")
    html = highlight(code, lexer, formatter)
    css = formatter.get_style_defs(".hl")
    return html, css


def _ext_for(lang: str) -> str:
    return {
        "python": "py", "typescript": "ts", "javascript": "js",
        "yaml": "yaml", "json": "json", "bash": "sh", "sh": "sh",
    }.get(lang.lower(), lang.lower())


# ── QR ───────────────────────────────────────────────────────────────────────


def _qr_svg(url: str) -> str:
    try:
        import segno
    except ImportError:
        return ""
    import io
    buf = io.BytesIO()
    segno.make(url, error="h").save(buf, kind="svg", scale=8, border=2, dark="#111", light="#fff", xmldecl=False)
    return buf.getvalue().decode("utf-8")


# ── Helpers ──────────────────────────────────────────────────────────────────


def _resolve(ctx: PipelineContext, rel: str) -> Path:
    return (ctx.spec_path.parent / rel).resolve()


def _placeholder_png(text: str, out: Path, brand) -> Path:
    from PIL import Image, ImageDraw, ImageFont
    img = Image.new("RGB", (CANVAS_W, CANVAS_H), (11, 18, 32))
    draw = ImageDraw.Draw(img)
    try:
        font = ImageFont.truetype("/System/Library/Fonts/Supplemental/Arial.ttf", 64)
    except Exception:
        font = ImageFont.load_default()
    draw.text((CANVAS_W / 2, CANVAS_H / 2), text, fill=(245, 158, 11), anchor="mm", font=font)
    img.save(out)
    return out


def _compose_split(left: Path, right: Path, ratio: float, out: Path) -> Path:
    from PIL import Image
    base = Image.new("RGB", (CANVAS_W, CANVAS_H), (11, 18, 32))
    gap = 24
    left_w = int((CANVAS_W - gap) * ratio)
    right_w = CANVAS_W - gap - left_w
    lh = CANVAS_H
    rh = CANVAS_H
    for side, target_w, target_h, x_off in [
        (left, left_w, lh, 0),
        (right, right_w, rh, left_w + gap),
    ]:
        im = Image.open(side).convert("RGB")
        im.thumbnail((target_w, target_h))
        paste_x = x_off + (target_w - im.width) // 2
        paste_y = (CANVAS_H - im.height) // 2
        base.paste(im, (paste_x, paste_y))
    base.save(out)
    return out
