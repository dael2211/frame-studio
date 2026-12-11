"""Background jobs: one subprocess per job, state in files.

    <root>/<id>/spec.json     kind and inputs
    <root>/<id>/status.json   state, progress, error
    <root>/<id>/log.txt       output of the job and its commands
    <root>/<id>/result.json   result of a done job

Jobs of an exclusive kind do not run at the same time.
"""

from __future__ import annotations

import contextlib
import datetime as dt
import os
import signal
import subprocess
import sys
import uuid
from pathlib import Path

from .files import read_json, write_json

ACTIVE = ("queued", "running")
RUNNER = "frame_studio.adapters.runner"


class JobError(RuntimeError):
    pass


def now_utc() -> str:
    return dt.datetime.now(dt.UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def _alive(pid: int | None) -> bool:
    if not pid:
        return False
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    try:
        return Path(f"/proc/{pid}/stat").read_text().split(")")[-1].split()[0] != "Z"
    except OSError:
        return True


class JobQueue:
    def __init__(self, root: Path, config_path: Path, exclusive: set[str]):
        self.root = root
        self.config_path = Path(config_path).resolve()
        self.exclusive = exclusive
        self.root.mkdir(parents=True, exist_ok=True)

    def status(self, job_id: str) -> dict:
        d = self.root / job_id
        st, spec = read_json(d / "status.json"), read_json(d / "spec.json")
        if st is None or spec is None:
            raise JobError(f"no job {job_id}")
        if st["state"] in ACTIVE and not _alive(st.get("pid")):
            st.update(state="failed", error="the job process ended without a final status", ended_utc=now_utc())
            write_json(d / "status.json", st)
        return {**st, "kind": spec["kind"], "inputs": spec["inputs"]}

    def list(self, limit: int = 50) -> list[dict]:
        out = []
        for d in sorted(self.root.iterdir(), key=lambda p: p.stat().st_mtime, reverse=True)[:limit]:
            try:
                out.append(self.status(d.name))
            except JobError:
                continue
        return out

    def active(self, kind: str, key: str | None = None) -> dict | None:
        return next(
            (
                j
                for j in self.list(limit=200)
                if j["state"] in ACTIVE and j["kind"] == kind and (key is None or j.get("key") == key)
            ),
            None,
        )

    def active_exclusive(self) -> dict | None:
        return next((j for j in self.list(limit=200) if j["state"] in ACTIVE and j["kind"] in self.exclusive), None)

    def start(self, kind: str, inputs: dict, key: str | None = None) -> dict:
        if kind in self.exclusive and (busy := self.active_exclusive()):
            raise JobError(f"job {busy['id']} ({busy['kind']}) runs. Wait for it to end")
        if key and (same := self.active(kind, key)):
            return same
        job_id = dt.datetime.now(dt.UTC).strftime("%Y%m%dT%H%M%S") + "-" + uuid.uuid4().hex[:6]
        d = self.root / job_id
        d.mkdir()
        write_json(d / "spec.json", {"kind": kind, "inputs": inputs})
        write_json(
            d / "status.json",
            {"id": job_id, "key": key, "state": "queued", "pid": None, "created_utc": now_utc(), "progress": {}},
        )
        env = {**os.environ, "FRAME_STUDIO_CONFIG": str(self.config_path)}
        with open(d / "log.txt", "ab") as log:
            proc = subprocess.Popen(
                [sys.executable, "-m", RUNNER, str(d)],
                stdout=log,
                stderr=subprocess.STDOUT,
                stdin=subprocess.DEVNULL,
                env=env,
                start_new_session=True,
            )
        st = read_json(d / "status.json")
        if st["state"] == "queued":
            st["pid"] = proc.pid
            write_json(d / "status.json", st)
        return self.status(job_id)

    def cancel(self, job_id: str) -> dict:
        st = self.status(job_id)
        if st["state"] in ACTIVE and st.get("pid"):
            with contextlib.suppress(ProcessLookupError):
                os.killpg(st["pid"], signal.SIGTERM)
            raw = read_json(self.root / job_id / "status.json")
            raw.update(state="cancelled", ended_utc=now_utc())
            write_json(self.root / job_id / "status.json", raw)
        return self.status(job_id)

    def log(self, job_id: str, offset: int = 0) -> tuple[str, int]:
        with open(self.root / job_id / "log.txt", "rb") as fh:
            fh.seek(offset)
            data = fh.read()
        return data.decode(errors="replace"), offset + len(data)

    def result(self, job_id: str) -> dict | None:
        return read_json(self.root / job_id / "result.json")
