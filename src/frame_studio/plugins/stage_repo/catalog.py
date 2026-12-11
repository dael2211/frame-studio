"""Campaign catalog: the files of the source manifests, found by md5 in the DVC listing of raw.dvc."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path, PurePosixPath

import yaml

from ...domain.video import Video
from .repo import StageRepo

ORIGIN = "campaign"


class CampaignCatalog:
    name = ORIGIN

    def __init__(self, repo: StageRepo):
        self.repo = repo

    def _dvc_cache(self) -> Path:
        out = subprocess.run(
            [self.repo.tool("dvc"), "cache", "dir"], cwd=self.repo.root, capture_output=True, text=True, check=True
        )
        return Path(out.stdout.strip())

    @staticmethod
    def _listing(raw_dvc: Path, cache: Path) -> dict[str, str]:
        """relpath -> md5 from the .dir object of a raw.dvc file. Empty if the object is not in the cache."""
        outs = (yaml.safe_load(raw_dvc.read_text()) or {}).get("outs") or []
        if not outs or not str(outs[0].get("md5", "")).endswith(".dir"):
            return {}
        md5 = outs[0]["md5"]
        obj = cache / "files" / "md5" / md5[:2] / md5[2:]
        if not obj.is_file():
            return {}
        prefix = outs[0].get("path", "raw")
        return {f"{prefix}/{e['relpath']}": e["md5"] for e in json.loads(obj.read_text())}

    def index(self) -> dict[str, Video]:
        out: dict[str, Video] = {}
        if not self.repo.campaigns_dir.is_dir():
            return out
        cache = self._dvc_cache()
        for cdir in sorted(self.repo.campaigns_dir.iterdir()):
            manifest, raw_dvc = cdir / "source.manifest.yaml", cdir / "raw.dvc"
            if manifest.is_file() and raw_dvc.is_file():
                out.update(self._campaign(cdir, yaml.safe_load(manifest.read_text()), self._listing(raw_dvc, cache)))
        return out

    @staticmethod
    def _campaign(cdir: Path, manifest: dict, listing: dict[str, str]) -> dict[str, Video]:
        out = {}
        for sess in manifest["recordings"].get("sessions", []):
            for fi, f in enumerate(sess["files"]):
                md5 = listing.get(f["path"])
                if md5 is None:
                    continue
                start = f.get("start_utc")
                ref = {
                    "campaign": cdir.name,
                    "session_id": sess["session_id"],
                    "file_index": fi,
                    "manifest_path": f["path"],
                    "n_frames": int(f["n_frames"]),
                    "frame_rate_hz": float(f["frame_rate_hz"]),
                    "start_utc": start if isinstance(start, str) else "",
                }
                path = cdir / f["path"]
                out[md5] = Video(
                    vid=md5,
                    name=path.name,
                    path=str(path),
                    bytes=path.stat().st_size if path.is_file() else 0,
                    origin=ORIGIN,
                    ref=ref,
                    ref_label=f"{cdir.name} · {sess['session_id']} · file {fi}",
                    expected_frames=ref["n_frames"],
                    selection_head={
                        k: ref[k] for k in ("campaign", "session_id", "file_index", "manifest_path", "n_frames")
                    },
                )
        return out


def selection_path(repo: StageRepo, video: Video) -> Path | None:
    """Selection file of a campaign video: campaigns/<c>/selections/<file stem>.selections.yaml."""
    if not video.ref or "campaign" not in video.ref:
        return None
    stem = PurePosixPath(video.ref["manifest_path"]).stem
    return repo.campaigns_dir / video.ref["campaign"] / "selections" / f"{stem}.selections.yaml"
