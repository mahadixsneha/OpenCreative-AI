"""Web dashboard (Phase 9).

Zero-build single-page dashboard served by the stdlib HTTP server so it runs
on Termux with no Node.js. (A React build remains possible later; requiring
Node on the phone would break the Termux-first rule.) Premium dark theme,
purple/violet accents, responsive. Every control calls the real backend API.

Security: binds 127.0.0.1 by default. Binding elsewhere requires
OPENCREATIVE_DASHBOARD_TOKEN and every API call must send it.
"""
from __future__ import annotations

import json
import os
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse

from .agent import Agent
from .config import Settings
from .db import Database
from .diagnostics import run_doctor
from .providers import ProviderConfig

PAGE = """<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>OpenCreative AI</title>
<style>
:root{--bg:#0f0a1e;--card:#1b1233;--accent:#8b5cf6;--accent2:#c084fc;--text:#f3efff;--muted:#a79fc4}
*{box-sizing:border-box}body{margin:0;font-family:system-ui,sans-serif;background:var(--bg);color:var(--text)}
header{padding:20px;background:linear-gradient(135deg,#2e1065,#581c87)}
h1{margin:0;font-size:24px}header p{color:var(--muted);margin:4px 0 0}
nav{display:flex;gap:8px;flex-wrap:wrap;padding:12px 20px}
nav button{background:var(--card);color:var(--text);border:1px solid #3b2a63;
border-radius:999px;padding:8px 16px;cursor:pointer}
nav button.active{background:var(--accent);border-color:var(--accent)}
main{padding:0 20px 32px;max-width:960px;margin:auto}
.card{background:var(--card);border:1px solid #3b2a63;border-radius:16px;padding:16px;margin:12px 0}
input,textarea{width:100%;background:#120b26;color:var(--text);border:1px solid #3b2a63;
border-radius:10px;padding:10px;margin:6px 0}
button.primary{background:var(--accent);color:#fff;border:0;border-radius:10px;padding:10px 20px;cursor:pointer}
pre{white-space:pre-wrap;word-break:break-word;color:var(--muted)}
.badge{color:var(--accent2);font-size:12px}
</style></head><body>
<header><h1>OpenCreative AI</h1><p>AI multimedia production — image, video, voice, music</p></header>
<nav id="nav"></nav><main id="main"></main>
<script>
const sections=["Overview","AI Chat","Projects","Jobs","Providers","Assets","Diagnostics"];
let current="Overview";
const nav=document.getElementById("nav"),main=document.getElementById("main");
function renderNav(){nav.innerHTML=sections.map(s=>
 `<button class="${s===current?'active':''}" onclick="go('${s}')">${s}</button>`).join("")}
async function api(path,opts){const r=await fetch(path,opts);return r.json()}
function esc(s){return String(s).replace(/[&<>"]/g,c=>({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;"}[c]))}
async function go(s){current=s;renderNav();
 if(s==="Overview"){const d=await api("/api/overview");
  main.innerHTML=`<div class="card"><h2>Overview</h2>
   <p>Projects: ${d.projects} · Jobs: ${d.jobs} · Providers: ${d.providers} · Assets: ${d.assets}</p>
   <p class="badge">Version ${d.version}</p></div>`}
 else if(s==="AI Chat"){main.innerHTML=`<div class="card"><h2>AI Chat</h2>
   <textarea id="msg" rows="3" placeholder="ঈদের 30 সেকেন্ডের কার্টুন রিল ভিডিও বানাও"></textarea>
   <button class="primary" onclick="chat()">Send</button><pre id="out"></pre></div>`}
 else if(s==="Projects"){const d=await api("/api/projects");
  main.innerHTML=`<div class="card"><h2>Projects</h2><input id="pname" placeholder="Project name">
   <button class="primary" onclick="createProject()">Create</button>`+
   d.projects.map(p=>`<p>${esc(p.name)} <span class="badge">${p.id} · ${p.status}</span></p>`).join("")+"</div>"}
 else if(s==="Jobs"){const d=await api("/api/jobs");
  main.innerHTML=`<div class="card"><h2>Job Queue</h2>`+
   (d.jobs.map(j=>`<p>${esc(j.kind)} <span class="badge">${j.id} · ${j.status} · ${esc(j.current_step||"-")}</span></p>`).join("")||"<p>No jobs yet.</p>")+"</div>"}
 else if(s==="Providers"){const d=await api("/api/providers");
  main.innerHTML=`<div class="card"><h2>Provider Manager</h2>`+
   (d.providers.map(p=>`<p>${esc(p.name)} <span class="badge">${p.category} · ${p.is_paid?"paid":"free"} · key ${p.api_key_set?"set":"missing"}</span></p>`).join("")||"<p>No providers yet. Add via CLI: opencreative providers add</p>")+"</div>"}
 else if(s==="Assets"){const d=await api("/api/assets");
  main.innerHTML=`<div class="card"><h2>Assets</h2>`+
   (d.assets.map(a=>`<p>${esc(a.kind)} <span class="badge">${esc(a.path)}</span></p>`).join("")||"<p>No assets yet.</p>")+"</div>"}
 else if(s==="Diagnostics"){const d=await api("/api/doctor");
  main.innerHTML=`<div class="card"><h2>System Diagnostics</h2>`+
   d.checks.map(c=>`<p>${c.ok?"OK":"FAIL"} ${esc(c.name)} <span class="badge">${esc(c.detail)}</span></p>`).join("")+"</div>"}
}
async function chat(){const msg=document.getElementById("msg").value;
 const d=await api("/api/chat",{method:"POST",headers:{"Content-Type":"application/json"},
 body:JSON.stringify({message:msg})});
 document.getElementById("out").textContent=d.reply||d.error}
async function createProject(){const name=document.getElementById("pname").value;
 await api("/api/projects",{method:"POST",headers:{"Content-Type":"application/json"},
 body:JSON.stringify({name})});go("Projects")}
go("Overview");
</script></body></html>"""


def make_handler(settings: Settings):
    token = os.environ.get("OPENCREATIVE_DASHBOARD_TOKEN", "")

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def _send(self, code: int, body: bytes, content_type: str):
            self.send_response(code)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def _json(self, code: int, payload: dict):
            self._send(code, json.dumps(payload, ensure_ascii=False).encode(),
                       "application/json; charset=utf-8")

        def _authorized(self) -> bool:
            if settings.host == "127.0.0.1":
                return True
            return bool(token) and self.headers.get("X-OpenCreative-Token") == token

        def do_GET(self):
            path = urlparse(self.path).path
            if path == "/":
                return self._send(200, PAGE.encode(), "text/html; charset=utf-8")
            if not self._authorized():
                return self._json(401, {"error": "unauthorized"})
            db = Database(settings.db_path)
            try:
                from . import __version__
                if path == "/api/overview":
                    return self._json(200, {
                        "version": __version__, "projects": len(db.list_projects()),
                        "jobs": len(db.list_tasks()), "providers": len(db.list_providers()),
                        "assets": len(db.list_assets())})
                if path == "/api/projects":
                    return self._json(200, {"projects": db.list_projects()})
                if path == "/api/jobs":
                    return self._json(200, {"jobs": db.list_tasks()})
                if path == "/api/providers":
                    return self._json(200, {"providers": [
                        ProviderConfig.from_row(r).masked() for r in db.list_providers()]})
                if path == "/api/assets":
                    return self._json(200, {"assets": db.list_assets()})
                if path == "/api/doctor":
                    return self._json(200, {"checks": run_doctor(settings)})
                return self._json(404, {"error": "not found"})
            finally:
                db.close()

        def do_POST(self):
            if not self._authorized():
                return self._json(401, {"error": "unauthorized"})
            length = int(self.headers.get("Content-Length", 0))
            if length > 1_000_000:
                return self._json(413, {"error": "request too large"})
            try:
                payload = json.loads(self.rfile.read(length) or b"{}")
            except json.JSONDecodeError:
                return self._json(400, {"error": "invalid JSON"})
            path = urlparse(self.path).path
            db = Database(settings.db_path)
            try:
                if path == "/api/chat":
                    message = str(payload.get("message", "")).strip()
                    if not message:
                        return self._json(400, {"error": "message required"})
                    result = Agent(settings, db).handle(message)
                    return self._json(200, {"reply": result["reply"],
                                            "task_id": result["task_id"],
                                            "intent": result["intent"]})
                if path == "/api/projects":
                    name = str(payload.get("name", "")).strip()
                    if not name:
                        return self._json(400, {"error": "name required"})
                    return self._json(201, {"project": db.create_project(name)})
                return self._json(404, {"error": "not found"})
            finally:
                db.close()

    return Handler


def serve(settings: Settings) -> None:
    if settings.host != "127.0.0.1" and not os.environ.get("OPENCREATIVE_DASHBOARD_TOKEN"):
        raise SystemExit(
            "Refusing to bind non-locally without OPENCREATIVE_DASHBOARD_TOKEN set.")
    settings.ensure_dirs()
    server = ThreadingHTTPServer((settings.host, settings.port), make_handler(settings))
    print(f"OpenCreative dashboard: http://{settings.host}:{settings.port} (Ctrl+C to stop)")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        server.shutdown()
