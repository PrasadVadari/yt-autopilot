"""Local dashboard: http://127.0.0.1:8050  (only on your laptop, not on the internet)."""
from __future__ import annotations

import threading
from pathlib import Path

from flask import Flask, abort, redirect, render_template_string, request, send_file, url_for

from .db import DB
from .llm import read_json

BASE = """<!doctype html><html lang="hi"><head><meta charset="utf-8"><title>YT Autopilot</title>
<meta name="viewport" content="width=device-width,initial-scale=1">
<style>
body{font-family:system-ui,'Segoe UI',sans-serif;margin:0;background:#0e1726;color:#f4f1ea}
a{color:#3dd6c6} header{padding:14px 24px;background:#16233a;display:flex;gap:24px;align-items:center}
header b{color:#f5b83d;font-size:18px} main{padding:20px 24px;max-width:1200px}
.kpis{display:grid;grid-template-columns:repeat(auto-fit,minmax(180px,1fr));gap:12px}
.k{background:#16233a;border-radius:10px;padding:14px}.k .v{font-size:26px;font-weight:700}.k .l{color:#9aa8bd;font-size:13px}
.bar{height:8px;background:#243450;border-radius:4px;margin-top:8px}.bar i{display:block;height:8px;background:#f5b83d;border-radius:4px}
table{width:100%;border-collapse:collapse;margin-top:12px;font-size:14px}td,th{padding:8px;border-bottom:1px solid #243450;text-align:left;vertical-align:top}
.st{padding:2px 8px;border-radius:10px;background:#243450;font-size:12px}
.awaiting_review{background:#f5b83d;color:#0e1726}.failed{background:#f06a6a}.scheduled,.published{background:#5bd68a;color:#0e1726}
.btn{background:#f5b83d;color:#0e1726;border:0;padding:10px 18px;border-radius:8px;font-weight:700;cursor:pointer}
.btn.r{background:#f06a6a;color:#fff}.box{background:#16233a;border-radius:10px;padding:14px;margin:14px 0}
pre{white-space:pre-wrap;font-size:13px;color:#cfd6e2} video{max-width:100%;border-radius:8px;background:#000}
.err{color:#f06a6a}.muted{color:#9aa8bd;font-size:13px}
</style></head><body><header><b>YT Autopilot</b><a href="/">Overview</a><a href="/errors">Errors</a></header>
<main>{{ body|safe }}</main></body></html>"""

OVERVIEW = """
<div class="kpis">
 <div class="k"><div class="v">{{s.subscribers}}</div><div class="l">Subscribers (YPP: 1,000)</div>
   <div class="bar"><i style="width:{{ [s.subscribers/10,100]|min }}%"></i></div></div>
 <div class="k"><div class="v">{{s.watch_hours_long_365d}}</div><div class="l">Long-form watch hours, 365 days (YPP: 8,000)</div>
   <div class="bar"><i style="width:{{ [s.watch_hours_long_365d/80,100]|min }}%"></i></div></div>
 <div class="k"><div class="v">{{s.views_28d}}</div><div class="l">Views, last 28 days</div></div>
 <div class="k"><div class="v">₹{{ s.revenue_28d_inr if s.revenue_28d_inr is not none else s.estimated_revenue_28d_inr }}</div>
   <div class="l">{{ 'Revenue (actual), 28 days' if s.revenue_28d_inr is not none else 'Estimated revenue if monetized, 28 days' }}</div></div>
 <div class="k"><div class="v">{{counts.made}}</div><div class="l">Videos made</div></div>
 <div class="k"><div class="v">{{counts.uploaded}}</div><div class="l">Uploaded / scheduled</div></div>
 <div class="k"><div class="v {{ 'err' if counts.failed else '' }}">{{counts.failed}}</div><div class="l">Failed tasks</div></div>
 <div class="k"><div class="v">{{counts.review}}</div><div class="l">Waiting for your review</div></div>
</div>
<p class="muted">Analytics updated: {{ (s.refreshed_at|local) if s.refreshed_at else 'never (connect YouTube: python run.py auth)' }}. Times are India time (IST).
CTR / impressions are not in the API — check them in YouTube Studio.</p>
<table><tr><th>#</th><th>Type</th><th>Topic / Title</th><th>Status</th><th>Public at</th><th>Views</th><th>Avg view %</th><th></th></tr>
{% for v in videos %}<tr><td>{{v.id}}</td><td>{{v.kind}}</td><td>{{ v.title or v.topic or '-' }}
{% if v.error %}<div class="err muted">{{ v.error[:180] }}</div>{% endif %}</td>
<td><span class="st {{v.status}}">{{v.status}}</span> {% if v.step %}<span class="muted">{{v.step}}</span>{% endif %}</td>
<td class="muted">{{ v.publish_at|local }}</td><td>{{ v.m.views if v.m else '' }}</td><td>{{ ('%.0f'|format(v.m.avg_view_pct)) if v.m and v.m.avg_view_pct else '' }}</td>
<td>{% if v.kind=='long' %}<a href="/video/{{v.id}}">open</a>{% endif %}
{% if v.youtube_id %} · <a href="https://youtu.be/{{v.youtube_id}}" target="_blank">YouTube</a>{% endif %}</td></tr>{% endfor %}
</table>"""

DETAIL = """
<h2>#{{v.id}} {{ seo.title or v.title or v.topic }}</h2>
<p><span class="st {{v.status}}">{{v.status}}</span> <span class="muted">{{ v.error or '' }}</span>
{% if v.publish_at %}<span class="muted"> · public at {{ v.publish_at|local }}</span>{% endif %}</p>
{% if v.status == 'awaiting_review' %}
<div class="box"><b>Review checklist (about 15 min):</b> watch at 1.5x · are the facts and numbers right? · does the voice
sound OK? · is the title honest? · do the Shorts make sense alone?
<form method="post" action="/video/{{v.id}}/decide" style="margin-top:10px">
<input name="note" placeholder="note (optional)" style="width:50%;padding:9px;border-radius:6px;border:0">
<button class="btn" name="d" value="approve">Approve &amp; schedule</button>
<button class="btn r" name="d" value="reject">Reject</button></form>
<p class="muted">After Approve, keep this window open until the video AND both Shorts show "scheduled" (about 5-15 min).</p></div>{% endif %}
{% if v.status == 'failed' %}<form method="post" action="/video/{{v.id}}/retry"><button class="btn">Retry from failed step</button></form>{% endif %}
{% if has_final %}<video controls preload="metadata" src="/file/{{v.id}}/final.mp4"></video>{% endif %}
{% for sh in shorts %}<div class="box"><b>Short:</b> {{ sh.title }} <span class="st {{sh.status}}">{{sh.status}}</span><br>
{% if sh.file %}<video controls preload="metadata" style="max-height:480px" src="/file/{{v.id}}/{{sh.file}}"></video>{% endif %}</div>{% endfor %}
{% if has_thumb %}<div class="box"><b>Thumbnail</b><br><img src="/file/{{v.id}}/thumbnail.jpg" style="max-width:480px;border-radius:8px"></div>{% endif %}
<div class="box"><b>Description</b><pre>{{ seo.description }}</pre><b>Tags:</b> <span class="muted">{{ (seo.tags or [])|join(', ') }}</span></div>
<div class="box"><b>Sources (check the numbers here)</b><ul>{% for s in script.sources or [] %}
<li><a href="{{s.url}}" target="_blank">{{s.title}}</a> <span class="muted">{{ s.used_for }}</span></li>{% endfor %}</ul></div>
<div class="box"><b>Script</b>{% for sc in script.scenes or [] %}<p><b>{{sc.id}}. [{{sc.visual.type}}]</b> {{sc.narration}}</p>{% endfor %}</div>
"""


def create_app(cfg, pipeline=None) -> Flask:
    app = Flask(__name__)
    db = DB(cfg.data_dir / "ytauto.db")

    @app.template_filter("local")
    def local_time(value):
        """UTC ISO time -> 'Sat 05 Dec, 06:30 PM' in the channel's timezone (IST)."""
        if not value:
            return ""
        try:
            from datetime import datetime
            from zoneinfo import ZoneInfo
            dt = datetime.fromisoformat(str(value))
            return dt.astimezone(ZoneInfo(cfg.get("publishing.timezone", "Asia/Kolkata"))).strftime("%a %d %b, %I:%M %p")
        except Exception:
            return value

    def page(body: str, **ctx) -> str:
        return render_template_string(BASE, body=render_template_string(body, **ctx))

    @app.route("/")
    def overview():
        from .agents.analytics import summary
        s = summary(cfg, db)
        metrics = db.video_metrics_map()
        videos = db.list_videos(limit=200)
        for v in videos:
            v["m"] = metrics.get(v.get("youtube_id") or "")
        longs = [v for v in videos if v["kind"] == "long"]
        counts = {"made": len([v for v in longs if v["status"] in ("awaiting_review", "approved", "scheduled", "published")]),
                  "uploaded": len([v for v in videos if v["status"] in ("scheduled", "published")]),
                  "failed": len([v for v in videos if v["status"] == "failed"]),
                  "review": len([v for v in longs if v["status"] == "awaiting_review"])}
        return page(OVERVIEW, s=type("S", (), s), counts=type("C", (), counts), videos=videos)

    @app.route("/video/<int:vid>")
    def detail(vid: int):
        try:
            v = db.get_video(vid)
        except KeyError:
            abort(404)
        wd = cfg.path(v["workdir"])
        shorts = []
        for sh in db.list_videos(kind="short", parent_id=vid):
            shorts.append({"title": sh["title"], "status": sh["status"], "file": sh["meta"].get("file")})
        return page(DETAIL, v=v, seo=read_json(wd / "seo.json", {}) or {}, script=read_json(wd / "script.json", {}) or {},
                    shorts=shorts, has_final=(wd / "final.mp4").exists(), has_thumb=(wd / "thumbnail.jpg").exists())

    @app.route("/video/<int:vid>/decide", methods=["POST"])
    def decide(vid: int):
        d = request.form.get("d")
        note = request.form.get("note", "")
        status = "approved" if d == "approve" else "rejected"
        db.update_video(vid, status=status, review_note=note)
        for sh in db.list_videos(kind="short", parent_id=vid):
            db.update_video(sh["id"], status=status)
        db.event("INFO", f"review: {status} {note}", vid, "review")
        if status == "approved" and pipeline is not None:
            threading.Thread(target=_safe_publish, args=(pipeline,), daemon=True).start()
        return redirect(url_for("detail", vid=vid))

    @app.route("/video/<int:vid>/retry", methods=["POST"])
    def retry(vid: int):
        db.update_video(vid, attempts=0)
        if pipeline is not None:
            threading.Thread(target=pipeline.advance, args=(vid,), daemon=True).start()
        return redirect(url_for("detail", vid=vid))

    @app.route("/file/<int:vid>/<path:name>")
    def file(vid: int, name: str):
        v = db.get_video(vid)
        wd = cfg.path(v["workdir"]).resolve()
        p = (wd / name).resolve()
        if wd not in p.parents or not p.exists():
            abort(404)
        return send_file(p, conditional=True)

    @app.route("/errors")
    def errors():
        evs = db.events(limit=300)
        body = "<h2>Errors and warnings</h2><table><tr><th>Time (UTC)</th><th>Video</th><th>Step</th><th>Message</th></tr>" + \
               "{% for e in evs %}{% if e.level != 'INFO' %}<tr><td class='muted'>{{e.ts|local}}</td><td>{{e.video_id or ''}}</td>" \
               "<td>{{e.step or ''}}</td><td class='{{ 'err' if e.level=='ERROR' else '' }}'><pre>{{e.message}}</pre></td></tr>" \
               "{% endif %}{% endfor %}</table><h3>Recent activity</h3><table>{% for e in evs[:60] %}<tr><td class='muted'>" \
               "{{e.ts}}</td><td>{{e.video_id or ''}}</td><td>{{e.step or ''}}</td><td>{{e.message[:200]}}</td></tr>{% endfor %}</table>"
        return page(body, evs=evs)

    return app


def _safe_publish(pipeline) -> None:
    try:
        pipeline.publish()
    except Exception as e:
        pipeline.db.event("ERROR", f"publish after approval failed: {e}", None, "publish")


def serve(cfg, pipeline=None) -> None:
    app = create_app(cfg, pipeline)
    app.run(host=cfg.get("dashboard.host", "127.0.0.1"), port=int(cfg.get("dashboard.port", 8050)), debug=False)
