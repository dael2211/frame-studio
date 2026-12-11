"""Video library: the videos of the catalogs and of the library folders.

A folder video with the md5 of a catalog video gets the reference of that catalog video.
"""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path

from ..domain.video import Video
from .ports import Catalog, Hasher

VIDEO_SUFFIXES = {".mp4", ".mkv", ".avi", ".mov", ".ts", ".m4v"}
FOLDER = "folder"


class Library:
    def __init__(self, folders: list[Path], catalogs: list[Catalog], hasher: Hasher):
        self.folders = folders
        self.catalogs = catalogs
        self.hasher = hasher
        self.videos: dict[str, Video] = {}

    def scan(self) -> dict[str, Video]:
        index: dict[str, Video] = {}
        for catalog in self.catalogs:
            index.update(catalog.index())
        videos = {vid: v for vid, v in index.items() if Path(v.path).is_file()}
        for path in self._folder_files():
            vid = self.hasher.md5(path)
            if vid in videos:
                continue
            known = index.get(vid)
            base = known or Video(vid=vid, name=path.name, path=str(path), bytes=0, origin=FOLDER)
            videos[vid] = replace(base, name=path.name, path=str(path), bytes=path.stat().st_size, origin=FOLDER)
        self.videos = videos
        return videos

    def get(self, vid: str) -> Video:
        if vid not in self.videos:
            self.scan()
        if vid not in self.videos:
            raise KeyError(f"no video with md5 {vid}")
        return self.videos[vid]

    def _folder_files(self) -> list[Path]:
        out = []
        for folder in self.folders:
            if folder.is_dir():
                out += [p for p in sorted(folder.iterdir()) if p.is_file() and p.suffix.lower() in VIDEO_SUFFIXES]
        return out
