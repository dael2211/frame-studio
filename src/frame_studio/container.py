"""Composition root: builds the services from the settings."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from . import plugins as plugin_registry
from .adapters.ffmpeg import FfmpegDecoder, FileProxyStore, find_tool
from .adapters.files import FileRunStore, Md5Cache, YamlSelectionStore, jpeg_writer
from .adapters.jobs import JobQueue
from .application.extraction import Extraction, canon_filters
from .application.library import Library
from .application.selections import Selections
from .plugins import JobHandler, Plugin
from .settings import Settings, config_path, load


@dataclass
class Services:
    settings: Settings
    decoder: FfmpegDecoder
    proxies: FileProxyStore
    library: Library
    selections: Selections
    runs: FileRunStore
    extraction: Extraction
    jobs: JobQueue
    plugins: list[Plugin]

    def job_handlers(self) -> dict[str, JobHandler]:
        handlers: dict[str, JobHandler] = {"proxy": self._proxy, "extract": self._extract}
        for plugin in self.plugins:
            handlers.update(plugin.job_handlers(self))
        return handlers

    def _proxy(self, ctx, vid: str) -> dict:
        return self.proxies.build(self.library.get(vid), ctx.progress)

    def _extract(self, ctx, vid: str, filters: dict) -> dict:
        run = self.extraction.run(vid, canon_filters(filters), ctx.progress)
        return {"run": run["run_sha256"], "counts": run["counts"]}


def build(path: Path | None = None) -> Services:
    settings = load(path)
    plugins = plugin_registry.load(settings.plugins)
    decoder = FfmpegDecoder(
        find_tool("ffmpeg", settings.tools.get("ffmpeg")), find_tool("ffprobe", settings.tools.get("ffprobe"))
    )
    proxies = FileProxyStore(settings.cache_dir / "proxies", decoder, settings.tools.get("font"))
    library = Library(
        settings.folders, [c for p in plugins for c in p.catalogs()], Md5Cache(settings.cache_dir / "md5-cache.json")
    )
    selections = Selections(
        YamlSelectionStore([loc for p in plugins for loc in p.locators()]), proxies, settings.author, settings.labels
    )
    runs = FileRunStore(settings.cache_dir / "runs")
    extraction = Extraction(
        library=library, selections=selections, proxies=proxies, decoder=decoder, runs=runs, writer=jpeg_writer
    )
    jobs = JobQueue(settings.cache_dir / "jobs", config_path(path), {k for p in plugins for k in p.exclusive_jobs})
    return Services(settings, decoder, proxies, library, selections, runs, extraction, jobs, plugins)
