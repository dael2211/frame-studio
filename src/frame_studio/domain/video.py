"""Video of the library. The id is the md5 of the file bytes."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field


@dataclass(frozen=True)
class Video:
    vid: str
    name: str
    path: str
    bytes: int
    origin: str  # name of the catalog that found the video
    ref: dict | None = None  # catalog reference of the video, for example a campaign file
    ref_label: str = ""  # the reference as text, for the UI
    expected_frames: int | None = None  # frame count from the catalog; None: not known
    selection_head: dict = field(default_factory=dict)  # catalog fields for the selection file head

    def to_dict(self) -> dict:
        return asdict(self)
