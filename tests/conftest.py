"""Shared fixtures. Tests that need ffmpeg are skipped when ffmpeg or ffprobe is not found."""

from __future__ import annotations

import shutil
import subprocess
import time
from pathlib import Path

import pytest

from frame_studio.adapters.ffmpeg import MediaError, find_tool


@pytest.fixture(scope="session")
def tools() -> dict[str, str]:
    try:
        return {"ffmpeg": find_tool("ffmpeg"), "ffprobe": find_tool("ffprobe")}
    except MediaError as exc:
        pytest.skip(str(exc))


@pytest.fixture(scope="session")
def sample_video(tools, tmp_path_factory) -> Path:
    """10 s test pattern, 160 x 120, 25 fps, keyframe each 25 frames, no B-frames."""
    out = tmp_path_factory.mktemp("videos") / "pattern.mp4"
    subprocess.run(
        [
            tools["ffmpeg"],
            "-v",
            "error",
            "-f",
            "lavfi",
            "-i",
            "testsrc=size=160x120:rate=25",
            "-t",
            "10",
            "-c:v",
            "libx264",
            "-g",
            "25",
            "-bf",
            "0",
            "-pix_fmt",
            "yuv420p",
            str(out),
        ],
        check=True,
    )
    return out


def wait_job(client, job: dict, timeout_s: float = 300) -> dict:
    """Poll a job until it ends. Fail with the job log when it does not end as done."""
    end = time.monotonic() + timeout_s
    while time.monotonic() < end:
        st = client.get(f"/api/jobs/{job['id']}").json()
        if st["state"] not in ("queued", "running"):
            assert st["state"] == "done", st
            return st
        time.sleep(0.3)
    raise AssertionError(f"job {job['id']} did not end in {timeout_s} s")


def copy_video(src: Path, folder: Path) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    return Path(shutil.copy(src, folder / src.name))
