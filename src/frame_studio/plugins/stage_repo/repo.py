"""Options of the stage repo plugin: the stage repo checkout, the project, the toolchain."""

from __future__ import annotations

import os
import re
from dataclasses import dataclass
from pathlib import Path

from ...settings import expand

TOOLS = ("dvc", "aievidence", "frame-extraction")


class StageRepoError(RuntimeError):
    pass


@dataclass(frozen=True)
class StageRepo:
    root: Path
    project: str
    toolchain_bin: Path
    evidence_repo: Path | None
    urn_namespace: str = ""

    @classmethod
    def of(cls, options: dict) -> StageRepo:
        missing = [k for k in ("repo", "project", "toolchain_bin") if not options.get(k)]
        if missing:
            raise StageRepoError(f"plugins.stage_repo: {', '.join(missing)} not set")
        repo = cls(
            root=expand(options["repo"]),
            project=str(options["project"]),
            toolchain_bin=expand(options["toolchain_bin"]),
            evidence_repo=expand(options["evidence_repo"]) if options.get("evidence_repo") else None,
            urn_namespace=str(options.get("urn_namespace") or ""),
        )
        if not (repo.project_dir / "project.yaml").is_file():
            raise StageRepoError(f"{repo.project_dir}/project.yaml does not exist. Check repo and project")
        for tool in TOOLS:
            if not (repo.toolchain_bin / tool).is_file():
                raise StageRepoError(f"{repo.toolchain_bin}/{tool} does not exist. Set toolchain_bin")
        return repo

    @property
    def project_dir(self) -> Path:
        return self.root / "projects" / self.project

    @property
    def campaigns_dir(self) -> Path:
        return self.project_dir / "campaigns"

    @property
    def register(self) -> Path:
        return self.project_dir / "evidence-cache" / "register" / f"{self.project}.yaml"

    def namespace(self) -> str:
        """URN namespace: the option, else the namespace of the first ID in the project register."""
        if self.urn_namespace:
            return self.urn_namespace
        text = self.register.read_text() if self.register.is_file() else ""
        found = re.search(rf"\b(urn:[a-z0-9-]+):{re.escape(self.project)}:", text)
        if not found:
            raise StageRepoError(f"no URN of {self.project} in {self.register}. Set urn_namespace")
        return found.group(1)

    def tool(self, name: str) -> str:
        return str(self.toolchain_bin / name)

    def env(self) -> dict:
        """Process environment with the toolchain first on PATH."""
        return {**os.environ, "PATH": f"{self.toolchain_bin}:{os.environ.get('PATH', '')}"}
