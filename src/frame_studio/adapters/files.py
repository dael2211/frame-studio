"""File adapters: atomic writes, md5 cache, selection files, run records, JPEG frames."""

from __future__ import annotations

import hashlib
import json
import os
import shutil
from collections.abc import Callable
from pathlib import Path

import cv2
import numpy as np
import yaml

from ..domain import selection
from ..domain.video import Video

SELECTION_SUFFIX = ".selections.yaml"
SELECTION_HEADER = "# frame-studio selections. Frame numbers are decode counts.\n"
THUMB_WIDTH = 320
FULL_QUALITY = 92
THUMB_QUALITY = 85

Locator = Callable[[Video], Path | None]


def write_atomic(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(text)
    os.replace(tmp, path)


def write_json(path: Path, data: dict) -> None:
    write_atomic(path, json.dumps(data, indent=1) + "\n")


def read_json(path: Path) -> dict | None:
    try:
        return json.loads(path.read_text())
    except (OSError, ValueError):
        return None


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


class Md5Cache:
    """md5 of a file, cached by path, size and modification time."""

    def __init__(self, path: Path):
        self.path = path
        self.cache: dict[str, str] = read_json(path) or {}

    def md5(self, path: Path) -> str:
        st = path.stat()
        key = f"{path}|{st.st_size}|{st.st_mtime_ns}"
        if key not in self.cache:
            h = hashlib.md5()
            with open(path, "rb") as fh:
                while chunk := fh.read(1 << 22):
                    h.update(chunk)
            self.cache[key] = h.hexdigest()
            write_atomic(self.path, json.dumps(self.cache))
        return self.cache[key]


class YamlSelectionStore:
    """Selection file at the path of the first locator that gives one, else next to the video."""

    def __init__(self, locators: list[Locator]):
        self.locators = locators

    def path(self, video: Video) -> Path:
        for locate in self.locators:
            if (found := locate(video)) is not None:
                return found
        return Path(video.path + SELECTION_SUFFIX)

    def load(self, video: Video) -> dict:
        path = self.path(video)
        if not path.is_file():
            return selection.empty(video)
        return selection.check_file(yaml.safe_load(path.read_text()) or {}, video, str(path))

    def save(self, video: Video, data: dict) -> Path:
        path = self.path(video)
        write_atomic(path, SELECTION_HEADER + yaml.safe_dump(data, sort_keys=False, allow_unicode=True, width=100))
        return path


class FileRunStore:
    """Run records and JPEG frames in <cache>/runs/<vid>/<run sha>/."""

    def __init__(self, root: Path):
        self.root = root

    def work_dir(self, vid: str) -> Path:
        work = self.root / vid / "work"
        shutil.rmtree(work, ignore_errors=True)
        work.mkdir(parents=True)
        return work

    def keep(self, vid: str, run: dict, work: Path) -> Path:
        out = self.root / vid / run["run_sha256"]
        shutil.rmtree(out, ignore_errors=True)
        work.rename(out)
        write_json(out / "run.json", run)
        return out

    def load(self, vid: str, sha: str) -> dict | None:
        return read_json(self.root / vid / sha / "run.json")

    def image(self, vid: str, sha: str, kind: str, name: str) -> Path | None:
        path = self.root / vid / sha / kind / name
        return path if kind in ("thumbs", "full") and "/" not in name and path.is_file() else None


def jpeg_writer(folder: Path) -> Callable[[int, np.ndarray], str]:
    """Writer of a full JPEG and a thumbnail per frame. Returns the file name."""
    (folder / "full").mkdir(parents=True, exist_ok=True)
    (folder / "thumbs").mkdir(parents=True, exist_ok=True)

    def write(index: int, bgr: np.ndarray) -> str:
        name = f"{index:07d}.jpg"
        cv2.imwrite(str(folder / "full" / name), bgr, [cv2.IMWRITE_JPEG_QUALITY, FULL_QUALITY])
        h, w = bgr.shape[:2]
        thumb = cv2.resize(bgr, (THUMB_WIDTH, int(h * THUMB_WIDTH / w)), interpolation=cv2.INTER_AREA)
        cv2.imwrite(str(folder / "thumbs" / name), thumb, [cv2.IMWRITE_JPEG_QUALITY, THUMB_QUALITY])
        return name

    return write
