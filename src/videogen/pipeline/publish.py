"""Stage 8: publish the final video.

Publishers:
 - local: just reports the path and emits a share card (JSON + copy-paste blurb)
 - loom:  uploads via Loom's API if LOOM_API_KEY is set, else falls back to local

Loom's upload endpoint requires an enterprise workspace token. If unavailable,
we save a `.loom-ready` marker with metadata so the user can drag-drop into Loom.
"""

from __future__ import annotations

import json
import os
from pathlib import Path

from videogen.pipeline import PipelineContext


def publish(ctx: PipelineContext) -> dict:
    pub = ctx.spec.sharing.publisher
    if pub == "loom":
        info = _publish_loom(ctx)
        if info.get("ok"):
            return info
        ctx.log.append("publish: loom unavailable — falling back to local")
    return _publish_local(ctx)


def _publish_local(ctx: PipelineContext) -> dict:
    info = {
        "ok": True,
        "publisher": "local",
        "video_path": str(ctx.final_path),
        "srt_path": str(ctx.srt_path),
        "title": ctx.spec.title,
        "duration_target_sec": ctx.spec.duration_target_sec,
        "share_blurb": _share_blurb(ctx),
    }
    (ctx.work_dir / "publish.json").write_text(json.dumps(info, indent=2))
    ctx.log.append(f"publish: local — {ctx.final_path}")
    return info


def _publish_loom(ctx: PipelineContext) -> dict:
    token = os.environ.get("LOOM_API_KEY")
    if not token:
        return {"ok": False, "reason": "LOOM_API_KEY not set"}
    try:
        import httpx
    except ImportError:
        return {"ok": False, "reason": "httpx not installed"}

    try:
        # Step 1: get upload URL
        with httpx.Client(timeout=60) as client:
            r = client.post(
                "https://api.loom.com/v1/videos",
                headers={"Authorization": f"Bearer {token}"},
                json={"name": ctx.spec.title, "privacy": _vis(ctx.spec.sharing.visibility)},
            )
            r.raise_for_status()
            meta = r.json()
            upload_url = meta["upload_url"]
            video_id = meta["id"]

            # Step 2: upload the file
            with open(ctx.final_path, "rb") as f:
                up = client.put(upload_url, content=f.read())
            up.raise_for_status()

            share_url = meta.get("share_url") or f"https://www.loom.com/share/{video_id}"

        info = {
            "ok": True,
            "publisher": "loom",
            "loom_id": video_id,
            "share_url": share_url,
            "video_path": str(ctx.final_path),
            "title": ctx.spec.title,
        }
        (ctx.work_dir / "publish.json").write_text(json.dumps(info, indent=2))
        ctx.log.append(f"publish: uploaded to Loom — {share_url}")
        return info
    except Exception as e:
        return {"ok": False, "reason": f"loom upload failed: {e}"}


def _vis(v):
    return {"team": "workspace", "org": "workspace", "public": "public"}.get(v or "team", "workspace")


def _share_blurb(ctx: PipelineContext) -> str:
    return (
        f"📹 {ctx.spec.title}\n"
        f"⏱ ~{int(ctx.spec.duration_target_sec)}s · "
        f"🎯 {ctx.spec.audience} · "
        f"🎵 {ctx.spec.tone}\n\n"
        f"Watch: {ctx.final_path}"
    )
