"""Job process: python -m frame_studio.adapters.runner <job dir>. The job queue starts it."""

from __future__ import annotations

import os
import subprocess
import sys
import traceback
from pathlib import Path

from ..container import build
from .files import read_json, write_json
from .jobs import now_utc


class JobContext:
    """Status, progress and command steps of one running job."""

    def __init__(self, job_dir: Path):
        self.dir = job_dir

    def status(self, **kw) -> None:
        st = read_json(self.dir / "status.json") or {}
        if st.get("state") == "cancelled":
            return
        st.update(kw)
        write_json(self.dir / "status.json", st)

    def progress(self, done: int, total: int | None, text: str = "") -> None:
        self.status(progress={"done": done, "total": total, "text": text})

    def steps(self, plan: list[dict], env: dict | None = None) -> None:
        """Run each step {title, cwd, cmd}. Stop at the first failure."""
        for i, step in enumerate(plan):
            self.progress(i, len(plan), step["title"])
            print(f"## {step['title']}: {' '.join(map(str, step['cmd']))}  (in {step['cwd']})", flush=True)
            rc = subprocess.run(
                [str(c) for c in step["cmd"]],
                cwd=step["cwd"],
                env=env or os.environ,
                stdout=sys.stdout,
                stderr=subprocess.STDOUT,
                check=False,
            ).returncode
            if rc != 0:
                raise RuntimeError(f"step '{step['title']}' failed with exit code {rc}. See the log")
        self.progress(len(plan), len(plan), "done")


def run(job_dir: Path) -> int:
    ctx = JobContext(job_dir)
    ctx.status(state="running", pid=os.getpid(), started_utc=now_utc())
    try:
        spec = read_json(job_dir / "spec.json")
        services = build()
        handler = services.job_handlers()[spec["kind"]]
        write_json(job_dir / "result.json", handler(ctx, **spec["inputs"]))
        ctx.status(state="done", ended_utc=now_utc())
        return 0
    except Exception as exc:
        traceback.print_exc()
        ctx.status(state="failed", error=str(exc), ended_utc=now_utc())
        return 1


if __name__ == "__main__":
    sys.exit(run(Path(sys.argv[1])))
