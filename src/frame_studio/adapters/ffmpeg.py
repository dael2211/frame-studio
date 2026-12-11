"""ffmpeg and ffprobe: probe, sequential decode, packet table, proxy video.

The decode is sequential with `-fps_mode passthrough`: frame i is the i-th decoded frame.
The proxy has one frame for each decoded source frame. Proxy frame i has the time i / fps, so
the player gets the frame index from the time. The decode index is burned into the top-left corner.
"""

from __future__ import annotations

import datetime as dt
import json
import os
import shutil
import subprocess
from collections.abc import Iterator
from fractions import Fraction
from pathlib import Path

import numpy as np

from ..application.ports import Progress
from ..domain.video import Video

PROXY_HEIGHT = 540
PROXY_GOP = 10
TIMESCALE = 90000
FONTS = ("/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf", "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf")
META = "meta.json"
PROXY = "proxy.mp4"


class MediaError(RuntimeError):
    pass


def find_tool(name: str, configured: str | None = None) -> str:
    """The configured path, then FRAME_STUDIO_<NAME>, then PATH."""
    found = configured or os.environ.get(f"FRAME_STUDIO_{name.upper()}") or shutil.which(name)
    if not found:
        raise MediaError(f"{name} not found: set tools.{name} in the config, FRAME_STUDIO_{name.upper()}, or PATH")
    return found


class FfmpegDecoder:
    def __init__(self, ffmpeg: str, ffprobe: str):
        self.ffmpeg, self.ffprobe = ffmpeg, ffprobe

    def _probe_out(self, *args: str) -> str:
        out = subprocess.run(
            [self.ffprobe, "-v", "error", "-select_streams", "v:0", *args], capture_output=True, text=True, check=False
        )
        if out.returncode != 0:
            raise MediaError(f"ffprobe failed: {out.stderr.strip()}")
        return out.stdout

    def probe(self, path: Path) -> dict:
        data = json.loads(
            self._probe_out(
                "-show_entries",
                "stream=codec_name,width,height,avg_frame_rate,r_frame_rate,nb_frames:format=duration",
                "-of",
                "json",
                str(path),
            )
        )
        if not data.get("streams"):
            raise MediaError(f"{path} has no video stream")
        s = data["streams"][0]
        return {
            "codec": s.get("codec_name"),
            "width": int(s["width"]),
            "height": int(s["height"]),
            "avg_frame_rate": s.get("avg_frame_rate"),
            "r_frame_rate": s.get("r_frame_rate"),
            "nb_frames": int(s["nb_frames"]) if str(s.get("nb_frames", "")).isdigit() else None,
            "duration_s": float(data.get("format", {}).get("duration") or 0.0),
        }

    def frames(self, path: Path, width: int, height: int) -> Iterator[np.ndarray]:
        size = width * height * 3
        proc = subprocess.Popen(
            [
                self.ffmpeg,
                "-v",
                "quiet",
                "-i",
                str(path),
                "-map",
                "0:v:0",
                "-fps_mode",
                "passthrough",
                "-f",
                "rawvideo",
                "-pix_fmt",
                "bgr24",
                "-",
            ],
            stdout=subprocess.PIPE,
        )
        try:
            while len(buf := proc.stdout.read(size)) == size:
                yield np.frombuffer(buf, np.uint8).reshape(height, width, 3)
        finally:
            proc.kill()
            proc.wait()

    def _packets(self, path: Path) -> list[tuple[float, str]]:
        rows = [
            x.split(",")
            for x in self._probe_out("-show_entries", "packet=pts_time,flags", "-of", "csv=p=0", str(path)).split()
            if x
        ]
        return sorted((float(r[0]), r[1] if len(r) > 1 else "") for r in rows if r[0] != "N/A")

    def packet_times(self, path: Path) -> list[float]:
        times = [t for t, _ in self._packets(path)]
        return [round(t - times[0], 6) for t in times] if times else []

    def key_flags(self, path: Path) -> list[bool]:
        return [flags.startswith("K") for _, flags in self._packets(path)]

    def count_packets(self, path: Path) -> int:
        out = self._probe_out("-count_packets", "-show_entries", "stream=nb_read_packets", "-of", "csv=p=0", str(path))
        return int(out.strip().split(",")[0])


def frame_rate(info: dict) -> float:
    for key in ("avg_frame_rate", "r_frame_rate"):
        try:
            value = float(Fraction(info.get(key) or "0/0"))
        except (ValueError, ZeroDivisionError):
            continue
        if 1.0 <= value <= 240.0:
            return round(value, 4)
    raise MediaError("the stream has no usable frame rate")


def _filter(fps: float, font: str | None) -> str:
    chain = [f"settb=1/{TIMESCALE}", f"setpts=round(N*{TIMESCALE}/{fps})", f"scale=-2:{PROXY_HEIGHT}"]
    if font:
        chain.append(
            f"drawtext=fontfile={font}:text='%{{frame_num}}':start_number=0:x=8:y=8:"
            "fontsize=26:fontcolor=white:box=1:boxcolor=black@0.6:boxborderw=4"
        )
    return ",".join(chain)


class FileProxyStore:
    """Proxy video and its facts in <cache>/proxies/<vid>/."""

    def __init__(self, root: Path, decoder: FfmpegDecoder, font: str | None = None):
        self.root, self.decoder = root, decoder
        self.font = font or next((f for f in FONTS if Path(f).is_file()), None)

    def meta(self, vid: str) -> dict | None:
        try:
            return json.loads((self.root / vid / META).read_text())
        except (OSError, ValueError):
            return None

    def file(self, vid: str) -> Path:
        return self.root / vid / PROXY

    def build(self, video: Video, progress: Progress) -> dict:
        src, out = Path(video.path), self.root / video.vid
        info = self.decoder.probe(src)
        fps = frame_rate(info)
        out.mkdir(parents=True, exist_ok=True)
        tmp = out / "proxy.tmp.mp4"
        cmd = [
            self.decoder.ffmpeg,
            "-v",
            "error",
            "-nostdin",
            "-y",
            "-i",
            str(src),
            "-map",
            "0:v:0",
            "-an",
            "-vf",
            _filter(fps, self.font),
            "-fps_mode",
            "passthrough",
            "-c:v",
            "libx264",
            "-preset",
            "veryfast",
            "-crf",
            "23",
            "-g",
            str(PROXY_GOP),
            "-bf",
            "0",
            "-pix_fmt",
            "yuv420p",
            "-video_track_timescale",
            str(TIMESCALE),
            "-movflags",
            "+faststart",
            "-progress",
            "pipe:1",
            str(tmp),
        ]
        total = video.expected_frames or info["nb_frames"]
        proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        for line in proc.stdout:
            if line.startswith("frame="):
                progress(int(line.split("=", 1)[1]), total, video.name)
        err = proc.stderr.read()
        if proc.wait() != 0:
            tmp.unlink(missing_ok=True)
            raise MediaError(f"ffmpeg failed on {src}: {err.strip()[-800:]}")
        n = self.decoder.count_packets(tmp)
        pts = self.decoder.packet_times(src)
        expected = video.expected_frames
        meta = {
            "vid": video.vid,
            "source": str(src),
            "proxy_fps": fps,
            "n_frames": n,
            "width": info["width"],
            "height": info["height"],
            "codec": info["codec"],
            "proxy_height": PROXY_HEIGHT,
            "gop": PROXY_GOP,
            "burn_in": bool(self.font),
            "source_pts": pts if len(pts) == n else None,
            "expected_frames": expected,
            "index_check": "not_checked" if expected is None else "ok" if n == expected else "mismatch",
            "built_utc": dt.datetime.now(dt.UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
        }
        os.replace(tmp, out / PROXY)
        (out / META).write_text(json.dumps(meta) + "\n")
        return meta
