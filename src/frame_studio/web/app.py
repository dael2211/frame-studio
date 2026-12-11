"""FastAPI app: pages, JSON API, proxy and frame files, job events (SSE)."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path

import jinja2
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, HTMLResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from sse_starlette.sse import EventSourceResponse

from .. import __version__
from ..adapters.jobs import ACTIVE, JobError
from ..application.extraction import ExtractionError, canon_filters
from ..application.selections import SelectionsError
from ..container import Services, build
from ..domain import rules, selection
from ..domain.video import Video

HERE = Path(__file__).parent
HEX = set("0123456789abcdef")


def _hex(value: str, length: int) -> bool:
    return len(value) == length and set(value) <= HEX


class _Lookup:
    """Path parameter checks shared by the routes. Each refusal is an HTTP error."""

    def __init__(self, s: Services):
        self.s = s

    def video(self, vid: str) -> Video:
        if not _hex(vid, 32):
            raise HTTPException(404, "video id is an md5")
        try:
            return self.s.library.get(vid)
        except KeyError as exc:
            raise HTTPException(404, str(exc)) from None

    def selection_file(self, video: Video) -> dict:
        try:
            return self.s.selections.load(video)
        except selection.SelectionError as exc:
            raise HTTPException(400, str(exc)) from None

    def plan(self, vid: str) -> dict:
        try:
            return self.s.extraction.plan(vid)
        except ExtractionError as exc:
            raise HTTPException(400, str(exc)) from None

    def run(self, vid: str, sha: str) -> dict:
        run = self.s.runs.load(vid, sha) if _hex(sha, 64) else None
        if run is None:
            raise HTTPException(404, f"no run {sha}")
        return run

    def job(self, job_id: str) -> dict:
        try:
            return self.s.jobs.status(job_id)
        except JobError as exc:
            raise HTTPException(404, str(exc)) from None


def create_app(config: Path | None = None, services: Services | None = None) -> FastAPI:
    s = services or build(config)
    app = FastAPI(title="frame-studio", version=__version__)
    app.mount("/static", StaticFiles(directory=HERE / "static"), name="static")
    for p in s.plugins:
        app.mount(f"/plugins/{p.name}/static", StaticFiles(directory=p.static_dir), name=f"{p.name}-static")
    tpl = _templates(s)
    get = _Lookup(s)
    _pages(app, tpl, get)
    _videos(app, s, get)
    _runs(app, s, get)
    _jobs(app, s, get)
    for p in s.plugins:
        app.include_router(p.router(s, tpl))
    return app


def _templates(s: Services) -> Jinja2Templates:
    loader = jinja2.ChoiceLoader(
        [jinja2.FileSystemLoader(HERE / "templates")] + [jinja2.FileSystemLoader(p.template_dir) for p in s.plugins]
    )
    tpl = Jinja2Templates(env=jinja2.Environment(loader=loader, autoescape=True))
    tpl.env.globals.update(
        version=__version__, nav=[n for p in s.plugins for n in p.nav], label=" · ".join(p.label for p in s.plugins)
    )
    return tpl


def _pages(app: FastAPI, tpl: Jinja2Templates, get: _Lookup) -> None:
    @app.get("/", response_class=HTMLResponse)
    def page_library(request: Request):
        return tpl.TemplateResponse(request, "library.html", {})

    @app.get("/video/{vid}", response_class=HTMLResponse)
    def page_video(request: Request, vid: str):
        return tpl.TemplateResponse(request, "player.html", {"video": get.video(vid)})

    @app.get("/video/{vid}/review", response_class=HTMLResponse)
    def page_review(request: Request, vid: str, run: str = ""):
        return tpl.TemplateResponse(request, "review.html", {"video": get.video(vid), "run": run})


def _videos(app: FastAPI, s: Services, get: _Lookup) -> None:
    @app.get("/api/videos")
    def api_videos():
        out = []
        for v in sorted(s.library.scan().values(), key=lambda v: (v.origin, v.name)):
            meta = s.proxies.meta(v.vid)
            out.append(
                {
                    **v.to_dict(),
                    **s.selections.summary(v),
                    "proxy": None if meta is None else {k: meta[k] for k in ("n_frames", "index_check")},
                }
            )
        return {"videos": out, "labels": s.settings.labels}

    @app.get("/api/videos/{vid}")
    def api_video(vid: str):
        video = get.video(vid)
        data = get.selection_file(video)
        return {
            "video": video.to_dict(),
            "meta": s.proxies.meta(vid),
            "selection_file": data,
            "status": selection.status(data),
            "path": str(s.selections.path(video)),
            "labels": s.settings.labels,
            "rules": {m: list(p) for m, p in rules.PARAMS.items()},
            "decoded": list(rules.DECODED),
            "proxy_job": s.jobs.active("proxy", vid),
            "extract_job": s.jobs.active("extract", vid),
        }

    @app.post("/api/videos/{vid}/proxy")
    def api_proxy(vid: str):
        get.video(vid)
        return s.jobs.start("proxy", {"vid": vid}, key=vid)

    @app.get("/media/{vid}/proxy.mp4")
    def media_proxy(vid: str):
        get.video(vid)
        path = s.proxies.file(vid)
        if not path.is_file():
            raise HTTPException(404, "no proxy. Build it first")
        return FileResponse(path, media_type="video/mp4")

    @app.get("/api/videos/{vid}/plan")
    def api_plan(vid: str):
        get.video(vid)
        return {"counts": get.plan(vid)}

    @app.put("/api/videos/{vid}/selections")
    async def api_save_selections(vid: str, request: Request):
        video = get.video(vid)
        body = await request.json()
        try:
            data = s.selections.save(video, body.get("selections") or [])
        except SelectionsError as exc:
            raise HTTPException(409, str(exc)) from None
        except (selection.SelectionError, rules.RuleError) as exc:
            raise HTTPException(400, str(exc)) from None
        return {"selection_file": data, "status": selection.status(data), "counts": get.plan(vid)}

    @app.post("/api/videos/{vid}/extract")
    async def api_extract(vid: str, request: Request):
        if not get.selection_file(get.video(vid))["selections"]:
            raise HTTPException(400, "the video has no selections")
        body = await request.json()
        return s.jobs.start("extract", {"vid": vid, "filters": canon_filters(body.get("filters"))}, key=vid)


def _runs(app: FastAPI, s: Services, get: _Lookup) -> None:
    @app.get("/api/videos/{vid}/runs/{sha}")
    def api_run(vid: str, sha: str):
        data = get.selection_file(get.video(vid))
        run = get.run(vid, sha)
        ex = data.get("extraction") or {}
        return {
            "run": run,
            "selection_file": data,
            "current": run["selections_sha256"] == selection.selections_sha(data["selections"]),
            "accepted_here": ex.get("run") == sha and selection.status(data) == "accepted",
        }

    @app.get("/runs/{vid}/{sha}/{kind}/{name}")
    def run_image(vid: str, sha: str, kind: str, name: str):
        get.video(vid)
        path = s.runs.image(vid, sha, kind, name) if _hex(sha, 64) else None
        if path is None:
            raise HTTPException(404)
        return FileResponse(path, media_type="image/jpeg")

    @app.post("/api/videos/{vid}/accept")
    async def api_accept(vid: str, request: Request):
        video = get.video(vid)
        body = await request.json()
        run = get.run(vid, str(body.get("run", "")))
        try:
            excluded = {int(k): str(v) for k, v in (body.get("excluded") or {}).items()}
            path = s.selections.accept(video, run, excluded)
        except (selection.SelectionError, ValueError) as exc:
            raise HTTPException(400, str(exc)) from None
        return {"path": str(path), "summary": s.selections.summary(video)}


def _jobs(app: FastAPI, s: Services, get: _Lookup) -> None:
    @app.get("/api/jobs")
    def api_jobs():
        return {"jobs": s.jobs.list()}

    @app.get("/api/jobs/{job_id}")
    def api_job(job_id: str):
        return {**get.job(job_id), "result": s.jobs.result(job_id)}

    @app.post("/api/jobs/{job_id}/cancel")
    def api_job_cancel(job_id: str):
        get.job(job_id)
        return s.jobs.cancel(job_id)

    @app.get("/api/jobs/{job_id}/events")
    async def api_job_events(job_id: str, request: Request):
        get.job(job_id)

        async def stream():
            offset = 0
            while not await request.is_disconnected():
                st = s.jobs.status(job_id)
                text, offset = s.jobs.log(job_id, offset)
                if text:
                    yield {"event": "log", "data": text}
                yield {"event": "status", "data": json.dumps({**st, "result": s.jobs.result(job_id)})}
                if st["state"] not in ACTIVE:
                    return
                await asyncio.sleep(0.5)

        return EventSourceResponse(stream())
