"""Stage repo plugin: campaign videos and dataset versions in a frame-extraction stage repo.

Needs the stage repo toolchain (dvc, aievidence, frame-extraction) in `toolchain_bin`.
Config:
  plugins:
    stage_repo: {repo, project, toolchain_bin, evidence_repo}
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, ClassVar

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import HTMLResponse

from ...adapters.jobs import JobError
from . import dataset, evidence
from .catalog import CampaignCatalog, selection_path
from .repo import StageRepo, StageRepoError
from .versions import Versions, next_step

HERE = Path(__file__).parent
EXCLUSIVE = {"pull", "allocate", "stage"}
STEP_PLANS = {"prepare": evidence.prepare_plan, "publish": evidence.publish_plan}


class StageRepoPlugin:
    name = "stage_repo"
    nav: ClassVar[list[tuple[str, str]]] = [("/dataset", "Dataset version"), ("/versions", "Dataset versions & jobs")]
    exclusive_jobs = EXCLUSIVE
    template_dir = HERE / "templates"
    static_dir = HERE / "static"

    def __init__(self, options: dict):
        self.repo = StageRepo.of(options)
        self.label = f"project {self.repo.project}"

    def catalogs(self) -> list:
        return [CampaignCatalog(self.repo)]

    def locators(self) -> list:
        return [lambda video: selection_path(self.repo, video)]

    def versions(self, services) -> Versions:
        return Versions(services.settings.cache_dir / "versions")

    # jobs

    def job_handlers(self, services) -> dict:
        repo, versions = self.repo, self.versions(services)

        def pull(ctx, campaign: str) -> dict:
            ctx.steps(
                [
                    {
                        "title": "dvc pull",
                        "cwd": repo.project_dir,
                        "cmd": [repo.tool("dvc"), "pull", f"campaigns/{campaign}/raw.dvc"],
                    }
                ],
                repo.env(),
            )
            return {"campaign": campaign}

        def allocate(ctx, name: str, version: str) -> dict:
            cmd, cwd = evidence.allocate_cmd(repo, name, version)
            ctx.steps(
                [{"title": "allocate", "cwd": cwd, "cmd": cmd}, *evidence.register_plan(repo, name, version)],
                repo.env(),
            )
            return {"name": name, "version": version}

        def stage(ctx, key: str, step: str) -> dict:
            v = versions.load(key)
            note = Path(v["note"])
            plan = (
                evidence.repro_plan(repo, v["written"])
                if step == "repro"
                else STEP_PLANS[step](repo, v["written"], note)
            )
            ctx.steps(plan, repo.env())
            versions.mark_done(key, step)
            return {"key": key, "step": step}

        return {"pull": pull, "allocate": allocate, "stage": stage}

    # routes

    def router(self, services, templates: Any) -> APIRouter:
        r, repo, versions = APIRouter(), self.repo, self.versions(services)

        def start(kind: str, inputs: dict, key: str | None = None) -> dict:
            try:
                return services.jobs.start(kind, inputs, key=key)
            except JobError as exc:
                raise HTTPException(400, str(exc)) from None

        @r.get("/dataset", response_class=HTMLResponse)
        def page_dataset(request: Request):
            return templates.TemplateResponse(request, "dataset.html", {})

        @r.get("/versions", response_class=HTMLResponse)
        def page_versions(request: Request):
            return templates.TemplateResponse(request, "versions.html", {})

        @r.get("/api/register/{name}/{version}")
        def api_registered(name: str, version: str):
            try:
                return {"urn": dataset.urn(repo, name, version), "registered": dataset.registered(repo, name, version)}
            except (StageRepoError, OSError) as exc:
                raise HTTPException(400, str(exc)) from None

        @r.post("/api/allocate")
        async def api_allocate(request: Request):
            body = await request.json()
            name, version = str(body.get("name", "")), str(body.get("version", ""))
            if not dataset.NAME_RE.match(name) or not dataset.VERSION_RE.match(version):
                raise HTTPException(400, "name: kebab-case; version: v1, v2, ...")
            if dataset.registered(repo, name, version):
                raise HTTPException(409, f"{dataset.urn(repo, name, version)} is in the register")
            try:
                evidence.allocate_cmd(repo, name, version)
            except evidence.EvidenceError as exc:
                raise HTTPException(400, str(exc)) from None
            return start("allocate", {"name": name, "version": version})

        @r.post("/api/versions")
        async def api_version_new(request: Request):
            body = await request.json()
            form = body.get("form") or {}
            try:
                bundle = dataset.gather(
                    repo, services.library, services.selections, [str(v) for v in body.get("videos") or []]
                )
                written = dataset.write(repo, bundle, form)
                note = evidence.decision_note(repo, written, form, services.settings.author)
            except (dataset.DatasetError, evidence.EvidenceError, KeyError, ValueError) as exc:
                raise HTTPException(400, str(exc)) from None
            return versions.save(written["key"], written, str(note))

        @r.get("/api/versions")
        def api_versions():
            branch = evidence.git(repo.root, "branch", "--show-current")
            return {
                "versions": [
                    {
                        **v,
                        "next": next_step(v),
                        "branch": branch,
                        "criterion_written": Path(v["note"]).is_file() and evidence.criterion_written(Path(v["note"])),
                    }
                    for v in versions.all()
                ]
            }

        @r.post("/api/versions/{key}/{step}")
        def api_version_step(key: str, step: str):
            try:
                v = versions.load(key)
            except KeyError as exc:
                raise HTTPException(404, str(exc)) from None
            if step != next_step(v):
                raise HTTPException(409, f"next step of {key} is {next_step(v)}, not {step}")
            if step == "prepare" and not evidence.criterion_written(Path(v["note"])):
                raise HTTPException(409, f"write the acceptance criterion in {v['note']} before the run")
            return start("stage", {"key": key, "step": step})

        @r.get("/api/campaigns")
        def api_campaigns():
            root = repo.campaigns_dir
            return {
                "campaigns": [
                    {"campaign": c.name, "raw_present": (c / "raw").is_dir()}
                    for c in sorted(root.iterdir())
                    if (c / "raw.dvc").is_file()
                ]
            }

        @r.post("/api/campaigns/{campaign}/pull")
        def api_pull(campaign: str):
            if "/" in campaign or not (repo.campaigns_dir / campaign / "raw.dvc").is_file():
                raise HTTPException(404, f"no campaign {campaign} with raw.dvc")
            return start("pull", {"campaign": campaign}, key=campaign)

        return r
