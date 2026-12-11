"""Ports: the interfaces that the use cases need. The adapters implement them."""

from __future__ import annotations

from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Protocol

import numpy as np

from ..domain.video import Video

Progress = Callable[[int, int | None, str], None]


class Decoder(Protocol):
    def probe(self, path: Path) -> dict:
        """codec, width, height, frame rates, nb_frames, duration_s."""

    def frames(self, path: Path, width: int, height: int) -> Iterator[np.ndarray]:
        """Each decoded frame (BGR, uint8) in decode order."""

    def packet_times(self, path: Path) -> list[float]:
        """Presentation time of each packet, sorted, from 0."""

    def key_flags(self, path: Path) -> list[bool]:
        """Keyframe flag of each packet, in presentation time order."""


class ProxyStore(Protocol):
    def meta(self, vid: str) -> dict | None:
        """Proxy facts: n_frames, proxy_fps, source_pts, index_check. None: no proxy."""

    def file(self, vid: str) -> Path:
        """The proxy video file."""

    def build(self, video: Video, progress: Progress) -> dict:
        """Write the proxy of the video. Return its facts."""


class Catalog(Protocol):
    name: str

    def index(self) -> dict[str, Video]:
        """md5 -> video of the catalog. The file of a video can be missing on this host."""


class Hasher(Protocol):
    def md5(self, path: Path) -> str:
        """md5 of the file bytes."""


class SelectionStore(Protocol):
    def path(self, video: Video) -> Path:
        """Location of the selection file of the video."""

    def load(self, video: Video) -> dict:
        """The selection file, or an empty file."""

    def save(self, video: Video, data: dict) -> Path:
        """Write the selection file. Return its path."""


class RunStore(Protocol):
    def work_dir(self, vid: str) -> Path:
        """Empty folder for a new run."""

    def keep(self, vid: str, run: dict, work: Path) -> Path:
        """Move the work folder to the run folder. Return the run folder."""

    def load(self, vid: str, sha: str) -> dict | None:
        """The run record, or None."""

    def image(self, vid: str, sha: str, kind: str, name: str) -> Path | None:
        """A JPEG of the run (kind thumbs or full), or None."""
